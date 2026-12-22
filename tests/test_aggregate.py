"""企业模型（aggregate.py）测试：主题聚合（group_by + count/sum）。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import aggregate as agg
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "aggregate")


def _job():
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    src = os.path.join(d, "src.db")
    tgt = os.path.join(d, "tgt.db")
    db = Db(f"sqlite:///{src}")
    db.execute("CREATE TABLE t_detail (id INTEGER, dept TEXT, amount REAL)")
    db.bulk_write("INSERT INTO t_detail (id, dept, amount)", "", 3,
                  [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0)])
    db.close()
    spec = {
        "name": "agg_t", "kind": "aggregate", "layer": "企业模型",
        "source": {"dsn": f"sqlite:///{src}", "table": "t_detail"},
        "target": {"dsn": f"sqlite:///{tgt}", "table": "dm_t"},
        "group_by": ["dept"],
        "metrics": [
            {"name": "cnt", "fn": "count", "column": "*", "dtype": "integer"},
            {"name": "amt", "fn": "sum", "column": "amount", "dtype": "numeric"},
        ],
    }
    path = os.path.join(d, "agg.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return path, d


def test_aggregate_run():
    path, d = _job()
    try:
        job = agg.load_aggregate_job(path)
        assert job.layer == "企业模型" and job.group_by == ["dept"]
        r = agg.run(job)
        assert r["rows"] == 2 and r["table"] == "dm_t"
        db = Db(job.target_dsn)
        rows = db.rows("SELECT dept, cnt, amt FROM dm_t ORDER BY dept")
        db.close()
        assert rows[0]["dept"] == "D1" and rows[0]["cnt"] == 2 and rows[0]["amt"] == 30.0
        assert rows[1]["dept"] == "D2" and rows[1]["cnt"] == 1
        assert agg.run(job)["rows"] == 2            # 重跑幂等
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_aggregate_rejects_bad_fn_and_kind():
    path, d = _job()
    try:
        spec = yaml.safe_load(open(path, encoding="utf-8"))
        spec["metrics"][0]["fn"] = "drop_table"
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
        with pytest.raises(agg.AggregateError):
            agg.load_aggregate_job(path)
        spec["kind"] = "sync"
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
        with pytest.raises(agg.AggregateError):
            agg.load_aggregate_job(path)
    finally:
        shutil.rmtree(d, ignore_errors=True)
