"""企业模型（aggregate.py）测试：主题聚合（group_by + count/sum + null_label）。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import aggregate as agg
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "tests")

DEFAULT_ROWS = [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0)]
# 4 行明细，其中 1 行 dept 为 NULL：配置 null_label 后应变成 3 组（含「未知」），count 总和仍是 4
NULL_ROWS = [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0), (4, None, 7.0)]


@pytest.fixture()
def workdir():
    d = os.path.join(TMP, "aggregate_" + uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _seed_detail(pg_src_dsn, rows):
    db = Db(pg_src_dsn)
    try:
        db.execute("DROP TABLE IF EXISTS t_detail")
        db.execute("CREATE TABLE t_detail (id INTEGER, dept TEXT, amount DOUBLE PRECISION)")
        db.bulk_write("INSERT INTO t_detail (id, dept, amount)", "", 3, rows)
    finally:
        db.close()


def _job(workdir, pg_src_dsn, pg_dst_dsn, rows=None, **over):
    _seed_detail(pg_src_dsn, DEFAULT_ROWS if rows is None else rows)
    d = os.path.join(workdir, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    spec = {
        "name": "agg_t", "kind": "aggregate", "layer": "企业模型",
        "source": {"dsn": pg_src_dsn, "table": "t_detail"},
        "target": {"dsn": pg_dst_dsn, "table": "dm_t"},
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


@pytest.fixture()
def make_agg_job(workdir, pg_src_dsn, pg_dst_dsn):
    def _make(rows=None, **over):
        return _job(workdir, pg_src_dsn, pg_dst_dsn, rows=rows, **over)
    return _make


def test_aggregate_run(make_agg_job):
    path, _ = make_agg_job()
    job = agg.load_aggregate_job(path)
    assert job.layer == "企业模型" and job.group_by == ["dept"]
    assert job.null_label is None                # 未配置 null_label
    r = agg.run(job)
    assert r["rows"] == 2 and r["table"] == "dm_t"
    db = Db(job.target_dsn)
    try:
        rows = db.rows("SELECT dept, cnt, amt FROM dm_t ORDER BY dept")
    finally:
        db.close()
    assert rows[0]["dept"] == "D1" and rows[0]["cnt"] == 2 and rows[0]["amt"] == 30.0
    assert rows[1]["dept"] == "D2" and rows[1]["cnt"] == 1
    assert agg.run(job)["rows"] == 2            # 重跑幂等


def test_aggregate_rejects_bad_fn_and_kind(make_agg_job):
    path, _ = make_agg_job()
    with open(path, encoding="utf-8") as f:
        spec = yaml.safe_load(f)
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


def test_null_group_kept_when_null_label_absent(make_agg_job):
    """未配置 null_label：NULL 维度单独成组（原行为，不静默过滤）。"""
    path, _ = make_agg_job(rows=NULL_ROWS)
    job = agg.load_aggregate_job(path)
    sql = agg.sql_of(job)
    assert "COALESCE" not in sql
    assert sql.startswith("SELECT dept, ")
    assert sql.endswith("GROUP BY dept")
    r = agg.run(job)
    assert r["rows"] == 3
    assert "COALESCE" not in r["sql"]
    db = Db(job.target_dsn)
    try:
        got = {row["dept"]: row for row in db.rows("SELECT dept, cnt, amt FROM dm_t")}
    finally:
        db.close()
    assert set(got) == {"D1", "D2", None}
    assert got[None]["cnt"] == 1 and got[None]["amt"] == 7.0
    assert sum(row["cnt"] for row in got.values()) == 4      # 总量守恒


def test_null_label_coalesces_null_group_without_losing_rows(make_agg_job):
    """配置 null_label：NULL 归到标签组，4 行 → 3 组（含「未知」），count 总和仍是 4。"""
    path, _ = make_agg_job(rows=NULL_ROWS, null_label="未知")
    job = agg.load_aggregate_job(path)
    assert job.null_label == "未知"
    sql = agg.sql_of(job)
    assert "SELECT COALESCE(dept, '未知') AS dept, " in sql
    assert "GROUP BY COALESCE(dept, '未知')" in sql
    r = agg.run(job)
    assert r["rows"] == 3 and r["sql"] == sql
    db = Db(job.target_dsn)
    try:
        out = db.rows("SELECT * FROM dm_t")
    finally:
        db.close()
    assert set(out[0]) == {"dept", "cnt", "amt"}             # 输出列不变
    got = {row["dept"]: row for row in out}
    assert set(got) == {"D1", "D2", "未知"}                  # 不再有 NULL 分组行
    assert got["未知"]["cnt"] == 1 and got["未知"]["amt"] == 7.0
    assert sum(row["cnt"] for row in out) == 4               # 指标守恒
    assert sum(row["amt"] for row in out) == 42.0


def test_null_label_escapes_single_quotes(make_agg_job):
    """标签里的单引号要转义成 ''，既不能语法错也不能被注入。"""
    rows = [(1, "O'Neil", 10.0), (2, None, 5.0)]
    path, _ = make_agg_job(rows=rows, null_label="未'知")
    job = agg.load_aggregate_job(path)
    sql = agg.sql_of(job)
    assert "COALESCE(dept, '未''知') AS dept" in sql
    assert "GROUP BY COALESCE(dept, '未''知')" in sql
    r = agg.run(job)
    assert r["rows"] == 2
    db = Db(job.target_dsn)
    try:
        got = {row["dept"]: row["cnt"] for row in db.rows("SELECT dept, cnt FROM dm_t")}
    finally:
        db.close()
    assert got == {"O'Neil": 1, "未'知": 1}


@pytest.mark.parametrize("bad", ["", "   ", "\t", 123, ["未知"], None])
def test_null_label_must_be_non_empty_string(bad, make_agg_job):
    """null_label 显式提供时必须是非空字符串（显式 null 也算提供，关掉就删掉该字段）。"""
    path, _ = make_agg_job(null_label=bad)
    with pytest.raises(agg.AggregateError):
        agg.load_aggregate_job(path)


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