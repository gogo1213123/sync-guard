"""企业模型（aggregate.py）测试：主题聚合（group_by + count/sum + null_label）。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import aggregate as agg
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "aggregate")

DEFAULT_ROWS = [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0)]
# 4 行明细，其中 1 行 dept 为 NULL：配置 null_label 后应变成 3 组（含「未知」），count 总和仍是 4
NULL_ROWS = [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0), (4, None, 7.0)]


def _job(rows=None, **over):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    src = os.path.join(d, "src.db")
    tgt = os.path.join(d, "tgt.db")
    db = Db(f"sqlite:///{src}")
    db.execute("CREATE TABLE t_detail (id INTEGER, dept TEXT, amount REAL)")
    db.bulk_write("INSERT INTO t_detail (id, dept, amount)", "", 3,
                  DEFAULT_ROWS if rows is None else rows)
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
    spec.update(over)
    path = os.path.join(d, "agg.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return path, d


def test_aggregate_run():
    path, d = _job()
    try:
        job = agg.load_aggregate_job(path)
        assert job.layer == "企业模型" and job.group_by == ["dept"]
        assert job.null_label is None                # 未配置 null_label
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


def test_null_group_kept_when_null_label_absent():
    """未配置 null_label：NULL 维度单独成组（原行为，不静默过滤）。"""
    path, d = _job(rows=NULL_ROWS)
    try:
        job = agg.load_aggregate_job(path)
        sql = agg.sql_of(job)
        assert "COALESCE" not in sql
        assert sql.startswith("SELECT dept, ")
        assert sql.endswith("GROUP BY dept")
        r = agg.run(job)
        assert r["rows"] == 3
        assert "COALESCE" not in r["sql"]
        db = Db(job.target_dsn)
        got = {row["dept"]: row for row in db.rows("SELECT dept, cnt, amt FROM dm_t")}
        db.close()
        assert set(got) == {"D1", "D2", None}
        assert got[None]["cnt"] == 1 and got[None]["amt"] == 7.0
        assert sum(row["cnt"] for row in got.values()) == 4      # 总量守恒
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_null_label_coalesces_null_group_without_losing_rows():
    """配置 null_label：NULL 归到标签组，4 行 → 3 组（含「未知」），count 总和仍是 4。"""
    path, d = _job(rows=NULL_ROWS, null_label="未知")
    try:
        job = agg.load_aggregate_job(path)
        assert job.null_label == "未知"
        sql = agg.sql_of(job)
        assert "SELECT COALESCE(dept, '未知') AS dept, " in sql
        assert "GROUP BY COALESCE(dept, '未知')" in sql
        r = agg.run(job)
        assert r["rows"] == 3 and r["sql"] == sql
        db = Db(job.target_dsn)
        out = db.rows("SELECT * FROM dm_t")
        db.close()
        assert set(out[0]) == {"dept", "cnt", "amt"}             # 输出列不变
        got = {row["dept"]: row for row in out}
        assert set(got) == {"D1", "D2", "未知"}                  # 不再有 NULL 分组行
        assert got["未知"]["cnt"] == 1 and got["未知"]["amt"] == 7.0
        assert sum(row["cnt"] for row in out) == 4               # 指标守恒
        assert sum(row["amt"] for row in out) == 42.0
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_null_label_escapes_single_quotes():
    """标签里的单引号要转义成 ''，既不能语法错也不能被注入。"""
    rows = [(1, "O'Neil", 10.0), (2, None, 5.0)]
    path, d = _job(rows=rows, null_label="未'知")
    try:
        job = agg.load_aggregate_job(path)
        sql = agg.sql_of(job)
        assert "COALESCE(dept, '未''知') AS dept" in sql
        assert "GROUP BY COALESCE(dept, '未''知')" in sql
        r = agg.run(job)
        assert r["rows"] == 2
        db = Db(job.target_dsn)
        got = {row["dept"]: row["cnt"] for row in db.rows("SELECT dept, cnt FROM dm_t")}
        db.close()
        assert got == {"O'Neil": 1, "未'知": 1}
    finally:
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.parametrize("bad", ["", "   ", "\t", 123, ["未知"], None])
def test_null_label_must_be_non_empty_string(bad):
    """null_label 显式提供时必须是非空字符串（显式 null 也算提供，关掉就删掉该字段）。"""
    path, d = _job(null_label=bad)
    try:
        with pytest.raises(agg.AggregateError):
            agg.load_aggregate_job(path)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_null_label_applies_to_every_group_by_column():
    """多列 group_by 时 SELECT / GROUP BY 的每一列都用同一 COALESCE 表达式。"""
    job = agg.AggregateJob(
        path="", name="multi", description="", layer="企业模型",
        source_dsn="", source_table="t_detail", target_dsn="", target_table="dm_multi",
        group_by=["dept", "diag"],
        metrics=[agg.Metric(name="cnt", fn="count", column="*", dtype="integer")],
        null_label="未知",
    )
    sql = agg.sql_of(job)
    assert sql == ("SELECT COALESCE(dept, '未知') AS dept, COALESCE(diag, '未知') AS diag, "
                   "COUNT(*) AS cnt FROM t_detail "
                   "GROUP BY COALESCE(dept, '未知'), COALESCE(diag, '未知')")
