"""v0.4：作业引用连接名。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import connstore as cs
from syncguard.config import ConfigError, load_job

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "connref")


@pytest.fixture()
def clean_home(monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _write_job(dirpath, name, src, tgt):
    raw = {
        "name": name,
        "source": src, "target": tgt,
        "key": ["visit_id", "diag_seq"],
        "columns": ["row_id", "visit_id", "diag_seq"],
        "shard": {"column": "row_id", "size": 100},
        "page": {"size": 10},
        "write": {"mode": "upsert", "unique_key": True, "tech_columns": True},
        "commit": {"mode": "per_shard"},
        "run_dir": os.path.join(dirpath, "runs"),
    }
    p = os.path.join(dirpath, name + ".yaml")
    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f, allow_unicode=True)
    return p


def test_connection_resolves_to_dsn(clean_home):
    cfg = load_job(os.path.join(PROJECT, "examples", "jobs", "outpatient_diag_conn.yaml"))
    assert cfg.source_dsn.endswith("/syncguard_src")
    assert cfg.target_dsn.endswith("/syncguard_dst")


def test_unknown_connection_raises(clean_home):
    d = os.path.join(TMP, "u" + uuid.uuid4().hex[:6])
    os.makedirs(d, exist_ok=True)
    p = _write_job(d, "j1", {"connection": "nope", "table": "t"},
                   {"connection": "demo_pg_dst", "table": "t2"})
    with pytest.raises(ConfigError) as e:
        load_job(p)
    assert "conn list" in str(e.value)


def test_dsn_and_connection_conflict(clean_home):
    d = os.path.join(TMP, "c" + uuid.uuid4().hex[:6])
    os.makedirs(d, exist_ok=True)
    p = _write_job(d, "j2",
                   {"connection": "demo_pg_src", "dsn": "postgresql://u@h/db", "table": "t"},
                   {"connection": "demo_pg_dst", "table": "t2"})
    with pytest.raises(ConfigError) as e:
        load_job(p)
    assert "二选一" in str(e.value)


def test_missing_both_raises(clean_home):
    d = os.path.join(TMP, "m" + uuid.uuid4().hex[:6])
    os.makedirs(d, exist_ok=True)
    p = _write_job(d, "j3", {"table": "t"}, {"connection": "demo_pg_dst", "table": "t2"})
    with pytest.raises(ConfigError) as e:
        load_job(p)
    assert "dsn 或 connection" in str(e.value)


def test_all_shipped_jobs_still_load(clean_home):
    d = os.path.join(PROJECT, "examples", "jobs")
    checked = 0
    for fn in os.listdir(d):
        if not fn.endswith(".yaml"):
            continue
        with open(os.path.join(d, fn), encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        if "fields" in raw:              # 映射规格不是 job 配置
            continue
        if raw.get("kind") == "indicator":   # 指标作业不是同步 job 配置
            continue
        if raw.get("kind") == "aggregate":   # 聚合作业也不是同步 job 配置
            continue
        if raw.get("kind") == "join":        # 融合作业也不是同步 job 配置
            continue
        load_job(os.path.join(d, fn))
        checked += 1
    assert checked >= 2