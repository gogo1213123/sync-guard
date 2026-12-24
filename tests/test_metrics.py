"""批次指标测试（PostgreSQL 隔离 schema）。"""
from syncguard import control, engine, metrics
from syncguard.db import Db
from syncguard.simulator import generate


def _prepare(cfg, rows=400):
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, rows)
    finally:
        src.close()


def test_metrics_after_batch(make_job):
    cfg = make_job("mx", rows=400, shard_size=100)
    _prepare(cfg, rows=400)
    bid = engine.run(cfg, log=lambda *a: None)["batch_id"]
    tgt = Db(cfg.target_dsn)
    try:
        m = metrics.batch_metrics(tgt, bid)
        assert m["rows_written"] == 400
        assert m["shards"] == 4
        assert m["shards_committed"] == 4
        assert m["wall_seconds"] is not None and m["wall_seconds"] >= 0
        assert m["shard_ms_total"] >= 0
        assert m["slowest_shard"]["shard_no"] in (1, 2, 3, 4)
        assert all(s["elapsed_ms"] is not None for s in control.list_shards(tgt, bid))
        assert "墙钟" in metrics.summary_line(m)
    finally:
        tgt.close()


def test_metrics_single_process_has_no_worker(make_job):
    cfg = make_job("mx_w", rows=200, shard_size=100)
    _prepare(cfg, rows=200)
    bid = engine.run(cfg, log=lambda *a: None)["batch_id"]
    tgt = Db(cfg.target_dsn)
    try:
        m = metrics.batch_metrics(tgt, bid)
        assert m["worker_count"] == 0
    finally:
        tgt.close()


def test_metrics_unknown_batch(make_job):
    cfg = make_job("mx_none", rows=10)
    _prepare(cfg, rows=10)
    tgt = Db(cfg.target_dsn)
    try:
        assert metrics.batch_metrics(tgt, "NOPE") == {}
    finally:
        tgt.close()