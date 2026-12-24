"""数据质量规则测试（PostgreSQL 隔离 schema）。"""
import os

import pytest
import yaml

from syncguard import engine, quality
from syncguard.config import ConfigError, load_job
from syncguard.db import Db
from syncguard.simulator import generate

RULES = [
    {"id": "gender_domain", "type": "domain", "column": "gender",
     "allowed": ["0", "1", "2", "9"], "severity": "fail", "desc": "性别码值"},
    {"id": "amount_range", "type": "range", "column": "amount", "min": 0, "max": 1000000,
     "severity": "fail", "desc": "金额范围"},
    {"id": "pk_unique", "type": "unique", "columns": ["visit_id", "diag_seq"],
     "severity": "fail", "desc": "主键唯一"},
    {"id": "dept_not_null", "type": "not_null", "column": "dept_code",
     "max_null_rate": 0.05, "severity": "warn", "desc": "科室缺失率"},
]


def _prepare(cfg, rows=200, dirty=0.0):
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, rows, dirty=dirty)
    finally:
        src.close()


def _job(make_job, name="q", **kw):
    cfg = make_job(name, rows=200, shard_size=100, **kw)
    cfg.quality_rules = list(RULES)
    return cfg


def test_quality_no_rules_returns_message(make_job):
    cfg = make_job("q_none", rows=20)
    res = quality.check(cfg, write=False)
    assert res["passed"] is None
    assert "未配置" in res["message"]


def test_quality_all_pass_on_clean_data(make_job):
    cfg = _job(make_job, "q_pass")
    _prepare(cfg, rows=200, dirty=0.0)
    engine.run(cfg, log=lambda *a: None)

    res = quality.check(cfg, write=False)
    assert res["passed"] is True
    assert res["summary"]["fail"] == 0
    assert res["checked_rows"] == 200
    status = {r["rule_id"]: r["status"] for r in res["rules"]}
    assert status["gender_domain"] == "PASS"
    assert status["pk_unique"] == "PASS"


def test_quality_domain_catches_dirty_codes(make_job):
    cfg = _job(make_job, "q_domain")
    _prepare(cfg, rows=200, dirty=0.5)      # 一半的性别/区划会掺脏码
    engine.run(cfg, log=lambda *a: None)

    res = quality.check(cfg, write=False)
    rule = {r["rule_id"]: r for r in res["rules"]}["gender_domain"]
    assert rule["status"] == "FAIL"
    assert rule["failed_rows"] > 0
    assert rule["detail"]["sample"], "FAIL 时应带样本值"


def test_quality_range_catches_negative_amount(make_job):
    cfg = _job(make_job, "q_range")
    _prepare(cfg, rows=100)
    engine.run(cfg, log=lambda *a: None)
    tgt = Db(cfg.target_dsn)
    try:
        tgt.execute(f"UPDATE {cfg.target_table} SET amount = -1 WHERE row_id = 1")
    finally:
        tgt.close()

    rule = {r["rule_id"]: r for r in quality.check(cfg, write=False)["rules"]}["amount_range"]
    assert rule["status"] == "FAIL"
    assert rule["failed_rows"] == 1


def test_quality_warn_only_downgrades(make_job):
    cfg = _job(make_job, "q_warn")
    _prepare(cfg, rows=100)
    engine.run(cfg, log=lambda *a: None)
    tgt = Db(cfg.target_dsn)
    try:
        tgt.execute(f"UPDATE {cfg.target_table} SET dept_code = NULL WHERE row_id <= 20")  # 20% 缺失
    finally:
        tgt.close()

    res = quality.check(cfg, write=False)
    rule = {r["rule_id"]: r for r in res["rules"]}["dept_not_null"]
    assert rule["status"] == "WARN"          # 超阈值但 severity=warn
    assert res["passed"] is True             # WARN 不阻断


def test_quality_unique_detects_duplicates(make_job):
    cfg = make_job("q_dup", rows=200, shard_size=100, mode="insert", unique=False)
    cfg.quality_rules = [{"id": "pk_unique", "type": "unique",
                          "columns": ["visit_id", "diag_seq"], "severity": "fail"}]
    _prepare(cfg, rows=200)
    engine.run(cfg, log=lambda *a: None)
    engine.run(cfg, log=lambda *a: None)

    res = quality.check(cfg, write=False)
    assert res["passed"] is False
    assert res["rules"][0]["failed_rows"] == 200


def test_quality_rules_validated_at_load(make_job):
    cfg = make_job("q_bad", rows=10)
    raw = {
        "name": "bad",
        "source": {"dsn": cfg.source_dsn, "table": "s"},
        "target": {"dsn": cfg.target_dsn, "table": "t"},
        "key": ["visit_id"],
        "columns": ["row_id", "visit_id"],
        "shard": {"column": "row_id", "size": 10},
        "quality": {"rules": [{"id": "r1", "type": "nope"}]},
    }
    p = os.path.join(os.path.dirname(cfg.path), "bad.yaml")
    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f, allow_unicode=True)
    with pytest.raises(ConfigError, match="type 只能是"):
        load_job(p)