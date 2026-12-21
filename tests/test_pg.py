"""PostgreSQL 端到端回归（默认跳过，没配环境变量就不跑）。

一次性准备（用管理员账号执行）：

    CREATE ROLE syncguard LOGIN PASSWORD '你的本地口令';
    CREATE DATABASE syncguard_src OWNER syncguard;
    CREATE DATABASE syncguard_dst OWNER syncguard;

运行：

    $env:SYNCGUARD_PG_SRC = 'postgresql://syncguard:口令@127.0.0.1:5432/syncguard_src'
    $env:SYNCGUARD_PG_DST = 'postgresql://syncguard:口令@127.0.0.1:5432/syncguard_dst'
    python -m pytest tests/test_pg.py -v
"""
import os
import uuid

import pytest
import yaml

from syncguard import control, engine
from syncguard.config import load_job
from syncguard.db import Db
from syncguard.reconcile import reconcile
from syncguard.simulator import generate

SRC = os.environ.get("SYNCGUARD_PG_SRC")
DST = os.environ.get("SYNCGUARD_PG_DST")
pytestmark = pytest.mark.skipif(
    not (SRC and DST), reason="未设置 SYNCGUARD_PG_SRC / SYNCGUARD_PG_DST")

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLUMNS = ["row_id", "visit_id", "diag_seq", "patient_key", "dept_code",
           "diag_code", "diag_name", "visit_time", "doctor_hash", "amount",
           "gender", "visit_type", "region_code"]


@pytest.fixture()
def pg_job():
    root = os.path.join(PROJECT, "_tmp", "pg", uuid.uuid4().hex[:8])
    os.makedirs(root, exist_ok=True)
    cfg = {
        "name": "pg_" + uuid.uuid4().hex[:6],
        "source": {"dsn": SRC, "table": "src_visit_diag"},
        "target": {"dsn": DST, "table": "dwd_visit_diag"},
        "key": ["visit_id", "diag_seq"],
        "columns": COLUMNS,
        "shard": {"column": "row_id", "size": 500},
        "page": {"size": 200, "mode": "keyset"},
        "write": {"mode": "upsert", "unique_key": True, "tech_columns": True,
                  "empty_source": "abort"},
        "commit": {"mode": "per_shard"},
        "run_dir": os.path.join(root, "runs"),
    }
    path = os.path.join(root, "job.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    return load_job(path)


def test_pg_crash_resume_and_reconcile(pg_job):
    engine.init_all(pg_job, force=True)
    src = Db(pg_job.source_dsn)
    generate(src, pg_job.source_table, 2000)

    with pytest.raises(engine.InjectedCrash):
        engine.run(pg_job, fault="crash", fault_shard=2, log=lambda *a: None)

    tgt = Db(pg_job.target_dsn)
    batch = control.latest_batch(tgt, pg_job.name)
    landed = tgt.scalar(
        f"SELECT COUNT(*) FROM {pg_job.target_table} WHERE _batch_id=?", (batch["batch_id"],))
    assert landed == 1000          # 分片1 已提交 + 分片2 数据已落库

    engine.run(pg_job, batch_id=batch["batch_id"], log=lambda *a: None)
    total = tgt.scalar(f"SELECT COUNT(*) FROM {pg_job.target_table}")
    assert total == 2000
    assert reconcile(pg_job, write_report=False)["passed"]


def test_pg_upsert_rerun_is_idempotent(pg_job):
    engine.init_all(pg_job, force=True)
    generate(Db(pg_job.source_dsn), pg_job.source_table, 1000)
    engine.run(pg_job, log=lambda *a: None)
    engine.run(pg_job, log=lambda *a: None)
    tgt = Db(pg_job.target_dsn)
    assert tgt.scalar(f"SELECT COUNT(*) FROM {pg_job.target_table}") == 1000

def test_pg_all_tables_and_columns_have_comments(pg_job):
    """重建表后，表和字段注释必须自动补齐（不依赖手工补丁）。"""
    engine.init_all(pg_job, force=True)
    tgt = Db(pg_job.target_dsn)

    no_table_comment = tgt.rows(
        "select c.relname as t from pg_class c "
        "join pg_namespace n on n.oid=c.relnamespace "
        "where n.nspname='public' and c.relkind='r' and obj_description(c.oid) is null")
    assert not no_table_comment, f"这些表没有注释：{no_table_comment}"

    missing = tgt.rows(
        "select c.relname as t, count(*) filter (where col_description(a.attrelid, a.attnum) is null) as miss "
        "from pg_class c join pg_namespace n on n.oid=c.relnamespace "
        "join pg_attribute a on a.attrelid=c.oid and a.attnum>0 and not a.attisdropped "
        "where n.nspname='public' and c.relkind='r' group by 1")
    assert missing, "没有找到任何表"
    assert all(r["miss"] == 0 for r in missing), f"存在缺注释的字段：{missing}"
def test_pg_rollback_restores_overwritten_rows(pg_job):
    """PG 端：覆盖前镜像 + 回滚还原。"""
    engine.init_all(pg_job, force=True)
    src = Db(pg_job.source_dsn)
    generate(src, pg_job.source_table, 120)
    b1 = engine.run(pg_job, log=lambda *a: None)["batch_id"]

    tgt = Db(pg_job.target_dsn)
    before = tgt.one(f"SELECT amount, _batch_id FROM {pg_job.target_table} WHERE row_id=1")
    src.execute(f"UPDATE {pg_job.source_table} SET amount = 1234.56 WHERE row_id = 1")
    b2 = engine.run(pg_job, log=lambda *a: None)["batch_id"]

    res = engine.rollback(pg_job, b2)
    assert res == {"deleted": 120, "restored": 120, "conflicts": 0}

    after = tgt.one(f"SELECT amount, _batch_id FROM {pg_job.target_table} WHERE row_id=1")
    assert after["_batch_id"] == b1
    assert after["amount"] == before["amount"]
def test_pg_multi_worker_claims_each_shard_once(pg_job):
    """3 个进程抢 8 个分片：每个分片只被一个进程处理，结果与单进程一致。"""
    engine.init_all(pg_job, force=True)
    generate(Db(pg_job.source_dsn), pg_job.source_table, 4000)     # shard_size=500 → 8 片

    stats = engine.run_parallel(pg_job, workers=3, log=lambda *a, **k: None)

    tgt = Db(pg_job.target_dsn)
    shards = control.list_shards(tgt, stats["batch_id"])
    assert len(shards) == 8
    assert all(s["status"] == "committed" for s in shards)
    assert all(s["worker"] for s in shards), "每个分片都应记录处理它的 worker"
    assert len({s["worker"] for s in shards}) >= 2, "3 个进程应当真的分摊了分片"

    assert tgt.scalar(f"SELECT COUNT(*) FROM {pg_job.target_table}") == 4000
    dup = tgt.scalar(
        f"SELECT COUNT(*) FROM (SELECT visit_id, diag_seq FROM {pg_job.target_table} "
        f"GROUP BY visit_id, diag_seq HAVING COUNT(*) > 1) d")
    assert dup == 0
    assert reconcile(pg_job, write_report=False)["passed"]



def test_pg_query_readonly():
    """可视化查询在 PG 上：列元数据 + 按字段取数 + LIMIT 生效。"""
    from syncguard import query as qy
    d = Db(SRC)
    tbl = "q_" + uuid.uuid4().hex[:6]
    with d.transaction():
        d.execute(f"CREATE TABLE {tbl} (id INT, name TEXT)")
        d.execute(f"INSERT INTO {tbl} VALUES (1,'甲'),(2,'乙'),(3,NULL)")
    try:
        tables = [t["display"] for t in qy.list_tables(SRC)]
        assert f"public.{tbl}" in tables

        cols = qy.list_columns(SRC, f"public.{tbl}")["columns"]
        assert [c["name"] for c in cols] == ["id", "name"]

        r = qy.select_rows(SRC, f"public.{tbl}", fields=["id"], limit=2)
        assert r["columns"] == ["id"]
        assert r["row_count"] == 2 and r["truncated"] is True

        # 不写 schema 也能查到（只有一张同名表时）
        assert qy.select_rows(SRC, tbl, limit=10)["row_count"] == 3

        # 条件查询：数值列「包含」要先把列转文本（PG: bigint ~~ text 会报操作符不存在）
        r = qy.select_rows(SRC, tbl, fields=["id"],
                           filters=[{"field": "id", "op": "contains", "value": "1"}])
        assert [x[0] for x in r["rows"]] == [1]
        r = qy.select_rows(SRC, tbl, fields=["id"],
                           filters=[{"field": "id", "op": ">=", "value": "2"}])
        assert sorted(x[0] for x in r["rows"]) == [2, 3]
    finally:
        d.execute(f"DROP TABLE IF EXISTS {tbl}")
        d.close()
