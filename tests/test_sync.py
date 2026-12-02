import pytest

from syncguard import control, engine
from syncguard.db import Db
from syncguard.extract import iter_rows, plan_shards
from syncguard.reconcile import reconcile
from syncguard.simulator import generate


def _prepare(cfg, rows=2000):
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, rows)
    return src


def _count(cfg, where="1=1", params=()):
    tgt = Db(cfg.target_dsn)
    return tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table} WHERE {where}", params)


def _distinct_keys(cfg):
    tgt = Db(cfg.target_dsn)
    return tgt.scalar(
        f"SELECT COUNT(*) FROM (SELECT visit_id, diag_seq FROM {cfg.target_table} "
        f"GROUP BY visit_id, diag_seq)")


# ---------- 抽取 ----------

def test_keyset_covers_every_row_exactly_once(make_job):
    cfg = make_job("keyset", rows=2000, shard_size=300, page_size=70)
    src = _prepare(cfg)
    seen = []
    for sh in plan_shards(src, cfg):
        for page in iter_rows(src, cfg, sh):
            seen.extend(r["row_id"] for r in page)
    assert sorted(seen) == list(range(1, 2001))


def test_shard_bounds_cover_full_range(make_job):
    cfg = make_job("bounds", rows=2000, shard_size=300)
    src = _prepare(cfg)
    shards = plan_shards(src, cfg)
    assert shards[0]["lo"] == 1 and shards[-1]["hi"] == 2000
    for a, b in zip(shards, shards[1:]):
        assert b["lo"] == a["hi"] + 1  # 区间连续无空洞


# ---------- 幂等 ----------

def test_upsert_rerun_is_idempotent(make_job):
    cfg = make_job("idem")
    _prepare(cfg)
    b1 = engine.run(cfg)["batch_id"]
    b2 = engine.run(cfg)["batch_id"]          # 新批次再跑一遍
    assert _count(cfg) == 2000
    assert _distinct_keys(cfg) == 2000
    assert b1 != b2


def test_append_rerun_creates_duplicates(make_job):
    """无唯一键 + 追加写：重跑必然重复，这是 P-03 的原型。"""
    cfg = make_job("append", mode="insert", unique=False)
    _prepare(cfg)
    engine.run(cfg)
    engine.run(cfg)
    tgt = Db(cfg.target_dsn)
    total = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}")
    distinct = tgt.scalar(
        f"SELECT COUNT(*) FROM (SELECT visit_id, diag_seq FROM {cfg.target_table} "
        f"GROUP BY visit_id, diag_seq)")
    assert total == 4000 and distinct == 2000

    res = reconcile(cfg, write_report=False)
    assert not res["passed"]
    layer = {l["layer"]: l for l in res["layers"]}
    assert layer["L3_keyset"]["detail"]["duplicate_keys_in_target"] == 2000


# ---------- 崩溃与恢复 ----------

def test_crash_then_resume_insert_mode(make_job):
    cfg = make_job("crash_insert", mode="insert", unique=False, shard_size=500)
    _prepare(cfg)
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=2, log=lambda *a: None)

    tgt = Db(cfg.target_dsn)
    batch = control.latest_batch(tgt, cfg.name)
    assert batch["status"] == "running"
    landed = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table} WHERE _batch_id=?",
                        (batch["batch_id"],))
    assert landed == 1000          # 分片 1 已提交 + 分片 2 数据已落库

    stats = engine.run(cfg, batch_id=batch["batch_id"], log=lambda *a: None)
    assert stats["recovered_rows"] == 500          # 分片 3 残行被按批次+分片清掉
    assert _count(cfg) == 2000
    assert _distinct_keys(cfg) == 2000
    assert reconcile(cfg, write_report=False)["passed"]


def test_crash_then_resume_upsert_mode(make_job):
    cfg = make_job("crash_upsert")
    _prepare(cfg)
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=2, log=lambda *a: None)
    tgt = Db(cfg.target_dsn)
    batch = control.latest_batch(tgt, cfg.name)
    stats = engine.run(cfg, batch_id=batch["batch_id"], log=lambda *a: None)
    assert stats["recovered_rows"] == 0            # upsert 直接重写，不删
    assert _count(cfg) == 2000
    assert reconcile(cfg, write_report=False)["passed"]


def test_crash_after_last_shard_still_resumable(make_job):
    cfg = make_job("crash_last", shard_size=500)
    _prepare(cfg)
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=4, log=lambda *a: None)
    tgt = Db(cfg.target_dsn)
    batch = control.latest_batch(tgt, cfg.name)
    engine.run(cfg, batch_id=batch["batch_id"], log=lambda *a: None)
    assert reconcile(cfg, write_report=False)["passed"]


# ---------- 对账 ----------

def test_reconcile_detects_deleted_rows(make_job):
    cfg = make_job("loss")
    _prepare(cfg)
    engine.run(cfg)
    assert reconcile(cfg, write_report=False)["passed"]

    tgt = Db(cfg.target_dsn)
    tgt.execute(f"DELETE FROM {cfg.target_table} WHERE row_id IN (5, 6, 7)")
    res = reconcile(cfg, write_report=False)
    layers = {l["layer"]: l for l in res["layers"]}
    assert not res["passed"]
    assert layers["L2_rowcount"]["detail"]["diff"] == -3
    assert layers["L4_fingerprint"]["detail"]["missing_in_target"] == 3


def test_reconcile_detects_silent_content_change(make_job):
    """行数、主键都对得上，但内容被改了一个字段。"""
    cfg = make_job("content")
    _prepare(cfg)
    engine.run(cfg)
    tgt = Db(cfg.target_dsn)
    tgt.execute(f"UPDATE {cfg.target_table} SET amount=999.99 WHERE row_id=10")

    res = reconcile(cfg, write_report=False)
    layers = {l["layer"]: l for l in res["layers"]}
    assert layers["L2_rowcount"]["status"] == "PASS"
    assert layers["L3_keyset"]["status"] == "PASS"
    assert layers["L4_fingerprint"]["status"] == "FAIL"
    assert layers["L4_fingerprint"]["detail"]["missing_in_target"] == 1
    assert layers["L4_fingerprint"]["detail"]["hash_column_mismatch"] == 1


def test_reconcile_after_rollback_fails_l2(make_job):
    cfg = make_job("rollback_then_recon")
    _prepare(cfg)
    bid = engine.run(cfg)["batch_id"]
    deleted = engine.rollback(cfg, bid)
    assert deleted == 2000
    res = reconcile(cfg, batch_id=bid, write_report=False)
    assert not res["passed"]


# ---------- 熔断与回滚 ----------

def test_empty_source_aborts_without_touching_target(make_job):
    cfg = make_job("empty")
    engine.init_all(cfg, force=True)
    with pytest.raises(engine.EmptySource):
        engine.run(cfg, log=lambda *a: None)
    assert _count(cfg) == 0


def test_rollback_removes_only_that_batch(make_job):
    cfg = make_job("rollback")
    _prepare(cfg)
    bid = engine.run(cfg)["batch_id"]

    tgt = Db(cfg.target_dsn)
    tgt.execute(
        f"INSERT INTO {cfg.target_table} (row_id, visit_id, diag_seq, patient_key, dept_code, "
        f"diag_code, diag_name, visit_time, doctor_hash, amount, "
        f"_batch_id, _shard_no, _row_hash, _loaded_at) "
        f"VALUES (999999,'VX1',1,'PX1','D01','E11.900','2型糖尿病','2026-01-01 00:00:00',"
        f"'deadbeef',1.0,'OTHER',0,'x','2026-01-01T00:00:00Z')")

    deleted = engine.rollback(cfg, bid)
    assert deleted == 2000
    assert _count(cfg) == 1
    assert _count(cfg, "_batch_id='OTHER'") == 1


def test_rollback_refused_when_no_batch_column(make_job):
    cfg = make_job("no_batch_col", tech=False)
    _prepare(cfg)
    bid = engine.run(cfg)["batch_id"]
    with pytest.raises(RuntimeError):
        engine.rollback(cfg, bid)