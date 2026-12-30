import pytest

from syncguard import control, engine
from syncguard.db import Db
from syncguard.extract import iter_rows, plan_shards
from syncguard.reconcile import reconcile
from syncguard.simulator import generate


def _prepare(cfg, rows=2000):
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, rows)
    except BaseException:
        src.close()
        raise
    return src


def _count(cfg, where="1=1", params=()):
    tgt = Db(cfg.target_dsn)
    try:
        return tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table} WHERE {where}", params)
    finally:
        tgt.close()


def _distinct_keys(cfg):
    tgt = Db(cfg.target_dsn)
    try:
        return tgt.scalar(
            f"SELECT COUNT(*) FROM (SELECT visit_id, diag_seq FROM {cfg.target_table} "
            f"GROUP BY visit_id, diag_seq) x")
    finally:
        tgt.close()


# ---------- 抽取 ----------

def test_keyset_covers_every_row_exactly_once(make_job):
    cfg = make_job("keyset", rows=2000, shard_size=300, page_size=70)
    src = _prepare(cfg)
    try:
        seen = []
        for sh in plan_shards(src, cfg):
            for page in iter_rows(src, cfg, sh):
                seen.extend(r["row_id"] for r in page)
    finally:
        src.close()
    assert sorted(seen) == list(range(1, 2001))


def test_shard_bounds_cover_full_range(make_job):
    cfg = make_job("bounds", rows=2000, shard_size=300)
    src = _prepare(cfg)
    try:
        shards = plan_shards(src, cfg)
    finally:
        src.close()
    assert shards[0]["lo"] == 1 and shards[-1]["hi"] == 2000
    for a, b in zip(shards, shards[1:]):
        assert b["lo"] == a["hi"] + 1  # 区间连续无空洞


# ---------- 幂等 ----------

def test_upsert_rerun_is_idempotent(make_job):
    cfg = make_job("idem")
    src = _prepare(cfg)
    src.close()
    b1 = engine.run(cfg)["batch_id"]
    b2 = engine.run(cfg)["batch_id"]          # 新批次再跑一遍
    assert _count(cfg) == 2000
    assert _distinct_keys(cfg) == 2000
    assert b1 != b2


def test_append_rerun_creates_duplicates(make_job):
    """无唯一键 + 追加写：重跑必然重复，这是 P-03 的原型。"""
    cfg = make_job("append", mode="insert", unique=False)
    src = _prepare(cfg)
    src.close()
    engine.run(cfg)
    engine.run(cfg)
    tgt = Db(cfg.target_dsn)
    try:
        total = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}")
        distinct = tgt.scalar(
            f"SELECT COUNT(*) FROM (SELECT visit_id, diag_seq FROM {cfg.target_table} "
            f"GROUP BY visit_id, diag_seq) x")
    finally:
        tgt.close()
    assert total == 4000 and distinct == 2000

    res = reconcile(cfg, write_report=False)
    assert not res["passed"]
    layer = {l["layer"]: l for l in res["layers"]}
    assert layer["L3_keyset"]["detail"]["duplicate_keys_in_target"] == 2000


# ---------- 崩溃与恢复 ----------

def test_crash_then_resume_insert_mode(make_job):
    cfg = make_job("crash_insert", mode="insert", unique=False, shard_size=500)
    src = _prepare(cfg)
    src.close()
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=2, log=lambda *a: None)

    tgt = Db(cfg.target_dsn)
    try:
        batch = control.latest_batch(tgt, cfg.name)
        assert batch["status"] == "running"
        landed = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table} WHERE _batch_id=?",
                            (batch["batch_id"],))
        assert landed == 1000          # 分片 1 已提交 + 分片 2 数据已落库
    finally:
        tgt.close()

    stats = engine.run(cfg, batch_id=batch["batch_id"], log=lambda *a: None)
    assert stats["recovered_rows"] == 500          # 分片 3 残行被按批次+分片清掉
    assert _count(cfg) == 2000
    assert _distinct_keys(cfg) == 2000
    assert reconcile(cfg, write_report=False)["passed"]


def test_crash_then_resume_upsert_mode(make_job):
    cfg = make_job("crash_upsert")
    src = _prepare(cfg)
    src.close()
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=2, log=lambda *a: None)
    tgt = Db(cfg.target_dsn)
    try:
        batch = control.latest_batch(tgt, cfg.name)
    finally:
        tgt.close()
    stats = engine.run(cfg, batch_id=batch["batch_id"], log=lambda *a: None)
    assert stats["recovered_rows"] == 0            # upsert 直接重写，不删
    assert _count(cfg) == 2000
    assert reconcile(cfg, write_report=False)["passed"]


def test_crash_after_last_shard_still_resumable(make_job):
    cfg = make_job("crash_last", shard_size=500)
    src = _prepare(cfg)
    src.close()
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, fault="crash", fault_shard=4, log=lambda *a: None)
    tgt = Db(cfg.target_dsn)
    try:
        batch = control.latest_batch(tgt, cfg.name)
    finally:
        tgt.close()
    engine.run(cfg, batch_id=batch["batch_id"], log=lambda *a: None)
    assert reconcile(cfg, write_report=False)["passed"]


# ---------- 对账 ----------

def test_reconcile_detects_deleted_rows(make_job):
    cfg = make_job("loss")
    src = _prepare(cfg)
    src.close()
    engine.run(cfg)
    assert reconcile(cfg, write_report=False)["passed"]

    tgt = Db(cfg.target_dsn)
    try:
        tgt.execute(f"DELETE FROM {cfg.target_table} WHERE row_id IN (5, 6, 7)")
    finally:
        tgt.close()
    res = reconcile(cfg, write_report=False)
    layers = {l["layer"]: l for l in res["layers"]}
    assert not res["passed"]
    assert layers["L2_rowcount"]["detail"]["diff"] == -3
    assert layers["L4_fingerprint"]["detail"]["missing_in_target"] == 3


def test_reconcile_detects_silent_content_change(make_job):
    """行数、主键都对得上，但内容被改了一个字段。"""
    cfg = make_job("content")
    src = _prepare(cfg)
    src.close()
    engine.run(cfg)
    tgt = Db(cfg.target_dsn)
    try:
        tgt.execute(f"UPDATE {cfg.target_table} SET amount=999.99 WHERE row_id=10")
    finally:
        tgt.close()

    res = reconcile(cfg, write_report=False)
    layers = {l["layer"]: l for l in res["layers"]}
    assert layers["L2_rowcount"]["status"] == "PASS"
    assert layers["L3_keyset"]["status"] == "PASS"
    assert layers["L4_fingerprint"]["status"] == "FAIL"
    assert layers["L4_fingerprint"]["detail"]["missing_in_target"] == 0
    assert layers["L4_fingerprint"]["detail"]["content_mismatch"] == 1
    assert layers["L4_fingerprint"]["detail"]["hash_column_mismatch"] == 1


def test_reconcile_after_rollback_fails_l2(make_job):
    cfg = make_job("rollback_then_recon")
    src = _prepare(cfg)
    src.close()
    bid = engine.run(cfg)["batch_id"]
    res = engine.rollback(cfg, bid)
    assert res["deleted"] == 2000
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
    src = _prepare(cfg)
    src.close()
    bid = engine.run(cfg)["batch_id"]

    tgt = Db(cfg.target_dsn)
    try:
        tgt.execute(
            f"INSERT INTO {cfg.target_table} (row_id, visit_id, diag_seq, patient_key, dept_code, "
            f"diag_code, diag_name, visit_time, doctor_hash, amount, "
            f"_batch_id, _shard_no, _row_hash, _loaded_at) "
            f"VALUES (999999,'VX1',1,'PX1','D01','E11.900','2型糖尿病','2026-01-01 00:00:00',"
            f"'deadbeef',1.0,'OTHER',0,'x','2026-01-01T00:00:00Z')")
    finally:
        tgt.close()

    res = engine.rollback(cfg, bid)
    assert res["deleted"] == 2000
    assert _count(cfg) == 1
    assert _count(cfg, "_batch_id='OTHER'") == 1


def test_rollback_refused_when_no_batch_column(make_job):
    cfg = make_job("no_batch_col", tech=False)
    src = _prepare(cfg)
    src.close()
    bid = engine.run(cfg)["batch_id"]
    with pytest.raises(RuntimeError):
        engine.rollback(cfg, bid)


# ---------- 覆盖前镜像与回滚还原 ----------

_quiet = lambda *a, **k: None


def _snapshot(cfg):
    tgt = Db(cfg.target_dsn)
    out = {}
    try:
        for r in tgt.rows(f"SELECT visit_id, diag_seq, amount, _batch_id FROM {cfg.target_table}"):
            amt = None if r["amount"] is None else float(r["amount"])
            out[(r["visit_id"], r["diag_seq"])] = (amt, r["_batch_id"])
    finally:
        tgt.close()
    return out


def test_rollback_restores_overwritten_rows(make_job):
    """批次 B 覆盖了 A 的行，回滚 B 后必须把 A 的原值还原回来。"""
    cfg = make_job("bak_restore", rows=100, shard_size=50)
    src = _prepare(cfg, rows=100)
    try:
        b1 = engine.run(cfg, log=_quiet)["batch_id"]
        before = _snapshot(cfg)

        src.execute(f"UPDATE {cfg.source_table} SET amount = COALESCE(amount,0) + 7.5 WHERE row_id <= 40")
    finally:
        src.close()
    b2 = engine.run(cfg, log=_quiet)["batch_id"]
    assert b2 != b1
    assert _count(cfg) == 100

    res = engine.rollback(cfg, b2)
    assert res == {"deleted": 100, "restored": 100, "conflicts": 0}
    assert _snapshot(cfg) == before


def test_rollback_skips_rows_overwritten_by_later_batch(make_job):
    """C 又覆盖了其中 5 行，回滚 B 时这 5 行必须跳过，不能破坏 C。"""
    cfg = make_job("bak_conflict", rows=100, shard_size=50)
    src = _prepare(cfg, rows=100)
    try:
        engine.run(cfg, log=_quiet)
        src.execute(f"UPDATE {cfg.source_table} SET amount = COALESCE(amount,0) + 1 WHERE row_id <= 40")
        b2 = engine.run(cfg, log=_quiet)["batch_id"]

        src.execute(f"DELETE FROM {cfg.source_table} WHERE row_id > 5")
        src.execute(f"UPDATE {cfg.source_table} SET amount = COALESCE(amount,0) + 2")
    finally:
        src.close()
    b3 = engine.run(cfg, log=_quiet)["batch_id"]
    assert _count(cfg, "_batch_id=?", (b3,)) == 5

    res = engine.rollback(cfg, b2)
    assert res == {"deleted": 95, "restored": 95, "conflicts": 5}
    assert _count(cfg, "_batch_id=?", (b3,)) == 5
    assert _count(cfg) == 100


def test_rollback_twice_is_refused(make_job):
    cfg = make_job("bak_twice", rows=60, shard_size=30)
    src = _prepare(cfg, rows=60)
    src.close()
    bid = engine.run(cfg, log=_quiet)["batch_id"]
    engine.rollback(cfg, bid)
    with pytest.raises(RuntimeError):
        engine.rollback(cfg, bid)


def test_upsert_keeps_first_batch_and_updates_last(make_job):
    """v3.0.1：upsert 覆盖后 _batch_id 变最后写入的批次，_first_batch_id 仍是首次写入的那批。"""
    cfg = make_job("first_batch", rows=100, shard_size=50)
    _prepare(cfg, rows=100).close()
    b1 = engine.run(cfg, log=_quiet)["batch_id"]
    b2 = engine.run(cfg, log=_quiet)["batch_id"]

    assert _count(cfg, "_batch_id=? AND _first_batch_id=?", (b2, b1)) == 100
    assert _count(cfg, "_batch_id=?", (b1,)) == 0


def test_rollback_reports_conflicts_after_later_batch_overwrote(make_job):
    """v3.0.1：本批创建的行被更晚批次覆盖 → 回滚它要报 conflicts（只统计、不删别人数据）。"""
    cfg = make_job("rb_conf", rows=100, shard_size=50)
    _prepare(cfg, rows=100).close()
    b1 = engine.run(cfg, log=_quiet)["batch_id"]
    b2 = engine.run(cfg, log=_quiet)["batch_id"]

    res = engine.rollback(cfg, b1)
    assert res["deleted"] == 0
    assert res["conflicts"] == 100
    assert _count(cfg, "_batch_id=?", (b2,)) == 100      # b2 的数据没被破坏
    assert _count(cfg) == 100


def test_rollback_two_batches_roundtrip(make_job):
    """v3.0.1：B1 → B2 覆盖 → 回滚 B2 回到 B1 的状态（_batch_id 还原成 B1）→ 再回滚 B1 全删。"""
    cfg = make_job("rb_two", rows=100, shard_size=50)
    _prepare(cfg, rows=100).close()
    b1 = engine.run(cfg, log=_quiet)["batch_id"]
    b2 = engine.run(cfg, log=_quiet)["batch_id"]

    res2 = engine.rollback(cfg, b2)
    assert res2 == {"deleted": 100, "restored": 100, "conflicts": 0}
    assert _count(cfg, "_batch_id=?", (b1,)) == 100
    assert _count(cfg, "_first_batch_id=?", (b1,)) == 100

    res1 = engine.rollback(cfg, b1)
    assert res1 == {"deleted": 100, "restored": 0, "conflicts": 0}
    assert _count(cfg) == 0


def test_reconcile_l2_reports_first_batch_rows(make_job):
    """v3.0.1：L2 详情带 first_batch_rows（本批首次写进来的行现在还剩多少）。"""
    cfg = make_job("rb_l2", rows=100, shard_size=50)
    _prepare(cfg, rows=100).close()
    b1 = engine.run(cfg, log=_quiet)["batch_id"]
    engine.run(cfg, log=_quiet)                       # b2 覆盖全部

    res = reconcile(cfg, batch_id=b1, write_report=False)
    l2 = [x for x in res["layers"] if x["layer"] == "L2_rowcount"][0]
    assert l2["status"] == "FAIL"                     # 本批行全被 b2 覆盖了
    assert l2["detail"]["target_rows"] == 0
    assert l2["detail"]["first_batch_rows"] == 100


def test_init_all_backfills_first_batch_column_for_old_table(make_job):
    """v3.0.1：升级前的老目标表（没有 _first_batch_id）→ init 补列并用 _batch_id 回填。"""
    cfg = make_job("mig_first", rows=10, shard_size=5)
    engine.init_all(cfg, force=True)
    tgt = Db(cfg.target_dsn)
    try:
        tgt.execute(f"ALTER TABLE {cfg.target_table} DROP COLUMN _first_batch_id")
        tgt.execute(
            f"INSERT INTO {cfg.target_table} (row_id, visit_id, diag_seq, patient_key, dept_code, "
            f"diag_code, diag_name, visit_time, doctor_hash, amount, "
            f"_batch_id, _shard_no, _row_hash, _loaded_at) "
            f"VALUES (1,'V1',1,'P1','D01','E11.900','2型糖尿病','2026-01-01 00:00:00',"
            f"'deadbeef',1.0,'BOLD',1,'x','2026-01-01T00:00:00Z')")
    finally:
        tgt.close()

    engine.init_all(cfg, force=False)                 # 应补列 + 回填

    tgt = Db(cfg.target_dsn)
    try:
        assert tgt.scalar(f"SELECT _first_batch_id FROM {cfg.target_table} WHERE visit_id='V1'") == "BOLD"
    finally:
        tgt.close()


def test_job_lock_blocks_second_run(make_job):
    """v3.0.2：同一作业单实例锁 —— 锁被占时 run 抛 JobBusy，不建批次。"""
    cfg = make_job("lock_one", rows=20, shard_size=10)
    _prepare(cfg, rows=20).close()

    other = Db(cfg.target_dsn)
    try:
        assert other.scalar("SELECT pg_try_advisory_lock(hashtext(?))",
                            (f"syncguard:{cfg.name}",)) is True
        with pytest.raises(engine.JobBusy):
            engine.run(cfg, log=_quiet)
        assert control.latest_batch(other, cfg.name) is None      # 没建批次
    finally:
        other.execute("SELECT pg_advisory_unlock(hashtext(?))", (f"syncguard:{cfg.name}",))
        other.close()

    stats = engine.run(cfg, log=_quiet)                           # 锁释放后正常
    assert stats["written"] == 20


def test_job_lock_released_after_run(make_job):
    """v3.0.2：run 结束（含异常）要把锁放掉，下一次运行 / 别的连接能拿到。"""
    cfg = make_job("lock_two", rows=10, shard_size=5)
    _prepare(cfg, rows=10).close()
    engine.run(cfg, log=_quiet)

    other = Db(cfg.target_dsn)
    try:
        assert other.scalar("SELECT pg_try_advisory_lock(hashtext(?))",
                            (f"syncguard:{cfg.name}",)) is True
        other.execute("SELECT pg_advisory_unlock(hashtext(?))", (f"syncguard:{cfg.name}",))
    finally:
        other.close()


def test_job_lock_blocks_run_parallel_too(make_job):
    """v3.0.2：run_parallel 也走同一把锁（父进程拿）。"""
    cfg = make_job("lock_par", rows=20, shard_size=10)
    _prepare(cfg, rows=20).close()
    other = Db(cfg.target_dsn)
    try:
        other.scalar("SELECT pg_try_advisory_lock(hashtext(?))", (f"syncguard:{cfg.name}",))
        with pytest.raises(engine.JobBusy):
            engine.run_parallel(cfg, workers=2, log=_quiet)
    finally:
        other.execute("SELECT pg_advisory_unlock(hashtext(?))", (f"syncguard:{cfg.name}",))
        other.close()
