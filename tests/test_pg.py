"""PostgreSQL 端到端回归：全部使用 conftest 的 sg_test 隔离 schema。"""
import uuid
from contextlib import closing

import pytest

from syncguard import control, engine
from syncguard.db import Db
from syncguard.reconcile import reconcile
from syncguard.simulator import generate


def test_pg_crash_resume_and_reconcile(make_job):
    cfg = make_job("pg_crash", shard_size=500, page_size=200)
    engine.init_all(cfg, force=True)
    with closing(Db(cfg.source_dsn)) as src:
        generate(src, cfg.source_table, 2000)

    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=2, log=lambda *a, **k: None)

    with closing(Db(cfg.target_dsn)) as tgt:
        batch = control.latest_batch(tgt, cfg.name)
        batch_id = batch["batch_id"]
        landed = tgt.scalar(
            f"SELECT COUNT(*) FROM {cfg.target_table} WHERE _batch_id=?", (batch_id,))
    assert landed == 1000          # 分片1 已提交 + 分片2 数据已落库

    engine.run(cfg, batch_id=batch_id, log=lambda *a, **k: None)
    with closing(Db(cfg.target_dsn)) as tgt:
        total = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}")
    assert total == 2000
    assert reconcile(cfg, write_report=False)["passed"]


def test_pg_upsert_rerun_is_idempotent(make_job):
    cfg = make_job("pg_upsert", shard_size=500, page_size=200)
    engine.init_all(cfg, force=True)
    with closing(Db(cfg.source_dsn)) as src:
        generate(src, cfg.source_table, 1000)
    engine.run(cfg, log=lambda *a, **k: None)
    engine.run(cfg, log=lambda *a, **k: None)
    with closing(Db(cfg.target_dsn)) as tgt:
        assert tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}") == 1000


def test_pg_all_tables_and_columns_have_comments(make_job):
    """重建表后，表和字段注释必须自动补齐（不依赖手工补丁）。"""
    cfg = make_job("pg_comments")
    engine.init_all(cfg, force=True)
    with closing(Db(cfg.target_dsn)) as tgt:
        no_table_comment = tgt.rows(
            "SELECT c.relname AS t FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND c.relkind = 'r' "
            "AND obj_description(c.oid) IS NULL"
        )
        assert not no_table_comment, f"这些表没有注释：{no_table_comment}"

        missing = tgt.rows(
            "SELECT c.relname AS t, "
            "COUNT(*) FILTER (WHERE col_description(a.attrelid, a.attnum) IS NULL) AS miss "
            "FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "JOIN pg_attribute a ON a.attrelid = c.oid "
            "AND a.attnum > 0 AND NOT a.attisdropped "
            "WHERE n.nspname = current_schema() AND c.relkind = 'r' "
            "GROUP BY 1"
        )
    assert missing, "没有找到任何表"
    assert all(r["miss"] == 0 for r in missing), f"存在缺注释的字段：{missing}"


def test_pg_rollback_restores_overwritten_rows(make_job):
    """PG 端：覆盖前镜像 + 回滚还原。"""
    cfg = make_job("pg_rollback", shard_size=500, page_size=200)
    engine.init_all(cfg, force=True)
    with closing(Db(cfg.source_dsn)) as src:
        generate(src, cfg.source_table, 120)
        src.execute(f"UPDATE {cfg.source_table} SET amount = 777.77 WHERE row_id = 1")
    b1 = engine.run(cfg, log=lambda *a, **k: None)["batch_id"]

    with closing(Db(cfg.target_dsn)) as tgt:
        before = tgt.one(
            f"SELECT amount, _batch_id FROM {cfg.target_table} WHERE row_id=1")
    with closing(Db(cfg.source_dsn)) as src:
        src.execute(f"UPDATE {cfg.source_table} SET amount = 1234.56 WHERE row_id = 1")
    b2 = engine.run(cfg, log=lambda *a, **k: None)["batch_id"]

    res = engine.rollback(cfg, b2)
    assert res == {"deleted": 120, "restored": 120, "conflicts": 0}

    with closing(Db(cfg.target_dsn)) as tgt:
        after = tgt.one(
            f"SELECT amount, _batch_id FROM {cfg.target_table} WHERE row_id=1")
    assert after["_batch_id"] == b1
    assert after["amount"] == before["amount"]


def test_pg_multi_worker_claims_each_shard_once(make_job):
    """3 个进程抢 8 个分片：每个分片只被一个进程处理，结果与单进程一致。"""
    cfg = make_job("pg_parallel", shard_size=500, page_size=200)
    engine.init_all(cfg, force=True)
    with closing(Db(cfg.source_dsn)) as src:
        generate(src, cfg.source_table, 4000)      # shard_size=500 → 8 片

    stats = engine.run_parallel(cfg, workers=3, log=lambda *a, **k: None)

    with closing(Db(cfg.target_dsn)) as tgt:
        shards = control.list_shards(tgt, stats["batch_id"])
        assert len(shards) == 8
        assert all(s["status"] == "committed" for s in shards)
        assert all(s["worker"] for s in shards), "每个分片都应记录处理它的 worker"
        assert len({s["worker"] for s in shards}) >= 2, "3 个进程应当真的分摊了分片"

        assert tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}") == 4000
        dup = tgt.scalar(
            f"SELECT COUNT(*) FROM (SELECT visit_id, diag_seq FROM {cfg.target_table} "
            f"GROUP BY visit_id, diag_seq HAVING COUNT(*) > 1) d")
    assert dup == 0
    assert reconcile(cfg, write_report=False)["passed"]


def test_pg_query_readonly(pg_src_dsn):
    """可视化查询在 PG 上：列元数据 + 按字段取数 + LIMIT 生效。"""
    from syncguard import query as qy

    tbl = "q_" + uuid.uuid4().hex[:6]
    with closing(Db(pg_src_dsn)) as d:
        schema = d.scalar("SELECT current_schema()")
        qualified = f"{schema}.{tbl}"
        with d.transaction():
            d.execute(f"CREATE TABLE {tbl} (id INT, name TEXT)")
            d.execute(f"INSERT INTO {tbl} VALUES (1,'甲'),(2,'乙'),(3,NULL)")

    tables = [t["display"] for t in qy.list_tables(pg_src_dsn)]
    assert qualified in tables

    cols = qy.list_columns(pg_src_dsn, qualified)["columns"]
    assert [c["name"] for c in cols] == ["id", "name"]

    r = qy.select_rows(pg_src_dsn, qualified, fields=["id"], limit=2)
    assert r["columns"] == ["id"]
    assert r["row_count"] == 2 and r["truncated"] is True

    # 不写 schema 也能查到（sg_test 中只有一张同名的 q_xxx 表）
    assert qy.select_rows(pg_src_dsn, tbl, limit=10)["row_count"] == 3

    # 条件查询：数值列「包含」要先把列转文本（PG: bigint ~~ text 会报操作符不存在）
    r = qy.select_rows(pg_src_dsn, qualified, fields=["id"],
                       filters=[{"field": "id", "op": "contains", "value": "1"}])
    assert [x[0] for x in r["rows"]] == [1]
    r = qy.select_rows(pg_src_dsn, qualified, fields=["id"],
                       filters=[{"field": "id", "op": ">=", "value": "2"}])
    assert sorted(x[0] for x in r["rows"]) == [2, 3]