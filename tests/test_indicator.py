"""指标开发模块（syncguard/indicator.py）测试：在 PostgreSQL 隔离 schema 中生成检验数据。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import indicator as ind
from syncguard.db import Db
from syncguard.simulator import generate_lab_report

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(PROJECT, "rules", "demo_gcp_rules.xlsx")
TMP = os.path.join(PROJECT, "_tmp", "tests")


@pytest.fixture()
def job(pg_src_dsn, pg_dst_dsn):
    d = os.path.join(TMP, "indicator_" + uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    cfg = {
        "name": "indicator_t",
        "kind": "indicator",
        "source": {"dsn": pg_src_dsn, "table": "src_lab_report",
                   "entity_column": "empi", "time_column": "report_time"},
        "target": {"dsn": pg_dst_dsn},
        "rules": {"file": RULES, "sheet": "演示病种"},
        "key": ["vid", "jcsj"],
        "run_dir": os.path.join(d, "runs"),
    }
    path = os.path.join(d, "job.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    j = ind.load_indicator_job(path)
    src = Db(j.source_dsn)
    try:
        src.execute(f"DROP TABLE IF EXISTS {j.source_table}")
        generate_lab_report(src, j.source_table, 150, seed=7)
    finally:
        src.close()
    yield j
    shutil.rmtree(d, ignore_errors=True)


def test_parse_rules():
    book = ind.parse_rules(RULES, "演示病种")
    assert book.forms() == ["血常规", "血糖"]
    m = book.module("血常规")
    assert m.target_table == "crf_xuechanggui"
    assert [f.code for f in m.enabled_fields] == ["hgb", "wbc", "plt"]
    assert [f.code for f in m.skipped_fields] == ["note"]
    assert m.fields[0].row_no == 2          # 表头是第 1 行，第一条数据在第 2 行
    assert m.fields[0].match_value == "血红蛋白测定"


def test_scaffold_artifacts(job):
    r = ind.do_scaffold(job, "血常规")
    art = r["artifacts"]
    for k in ("probe", "extract", "plan"):
        assert os.path.exists(art[k])
    with open(art["extract"], encoding="utf-8") as f:
        ext = f.read()
    assert "MAX(CASE WHEN" in ext and "血红蛋白测定" in ext and "AS hgb" in ext
    with open(art["probe"], encoding="utf-8") as f:
        probe = f.read()
    assert "Q0" in probe and "血红蛋白测定" in probe and "Q2.hgb" in probe
    with open(art["plan"], encoding="utf-8") as f:
        plan = f.read()
    assert "规则行" in plan and "未覆盖项" in plan and "note" in plan


def test_load_and_verify_pass(job):
    ind.do_scaffold(job, "血常规")
    r = ind.do_load(job, "血常规")
    assert r["rows"] > 0
    v = ind.do_verify(job, "血常规")
    assert v["passed"] is True
    assert all(c["status"] == "PASS" for c in v["checks"])
    detail = ind.module_detail(job, "血常规")
    assert detail["status"] == "verified"
    assert len(detail["checks"]) == len(v["checks"])


def test_verify_detects_bad_data(job):
    ind.do_load(job, "血常规")
    tgt = Db(job.target_dsn)
    try:
        tgt.execute("UPDATE crf_xuechanggui SET hgb = NULL")
        tgt.execute("INSERT INTO crf_xuechanggui(vid, jcsj, hgb, wbc, plt) "
                    "SELECT vid, jcsj, hgb, wbc, plt FROM crf_xuechanggui LIMIT 1")
    finally:
        tgt.close()
    v = ind.do_verify(job, "血常规")
    assert v["passed"] is False
    assert v["status"] == "failed"
    bad = [c["check"] for c in v["checks"] if c["status"] == "FAIL"]
    assert any("非空率" in c for c in bad)
    assert any("主键重复" in c for c in bad)


def test_list_modules_shows_status(job):
    before = ind.list_modules(job)
    assert [i["form"] for i in before["items"]] == ["血常规", "血糖"]
    assert all(i["status"] == "todo" for i in before["items"])
    ind.do_load(job, "血糖")
    after = ind.list_modules(job)
    xt = [i for i in after["items"] if i["form"] == "血糖"][0]
    assert xt["status"] == "loaded" and xt["loaded_rows"] > 0