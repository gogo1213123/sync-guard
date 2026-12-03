"""批次指标：墙钟耗时、吞吐、分片耗时与最慢分片。

只从控制面（ctl_batch / ctl_shard）算，不碰业务表、不依赖外部指标系统。
时间戳兼容两种后端：SQLite 存 ISO 文本，PG 直接返回 datetime。
"""
from __future__ import annotations

from datetime import datetime

from syncguard import control
from syncguard.db import Db


def _parse_ts(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    s = str(v).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def batch_metrics(db: Db, batch_id: str) -> dict:
    b = control.get_batch(db, batch_id)
    if not b:
        return {}
    shards = control.list_shards(db, batch_id)

    t0, t1 = _parse_ts(b["started_at"]), _parse_ts(b["finished_at"])
    wall = (t1 - t0).total_seconds() if (t0 and t1) else None

    rows = sum((s["rows_written"] or 0) for s in shards)
    done = [s for s in shards if s["status"] == "committed"]
    ms = [s["elapsed_ms"] for s in shards if s.get("elapsed_ms") is not None]
    slowest = None
    if done:
        s = max(done, key=lambda x: (x.get("elapsed_ms") or 0))
        slowest = {"shard_no": s["shard_no"],
                   "elapsed_ms": s.get("elapsed_ms") or 0,
                   "rows_written": s["rows_written"] or 0}

    return {
        "batch_id": batch_id,
        "status": b["status"],
        "shards": len(shards),
        "shards_committed": len(done),
        "rows_written": rows,
        "wall_seconds": round(wall, 3) if wall is not None else None,
        "rows_per_sec": round(rows / wall, 1) if (wall and wall > 0) else None,
        "shard_ms_total": sum(ms),
        "shard_ms_avg": round(sum(ms) / len(ms), 1) if ms else None,
        "slowest_shard": slowest,
        "worker_count": len({s.get("worker") for s in shards if s.get("worker")}),
    }


def summary_line(m: dict) -> str:
    if not m:
        return "指标：无批次数据"
    wall = "-" if m["wall_seconds"] is None else f"{m['wall_seconds']:.2f}"
    rps = "-" if m["rows_per_sec"] is None else f"{m['rows_per_sec']:.0f}"
    slow = m["slowest_shard"]
    tail = (f"最慢分片 #{slow['shard_no']} {slow['elapsed_ms']} ms"
            if slow else "无已完成分片")
    par = f"  并行度 {m['worker_count']}" if m["worker_count"] else ""
    return (f"指标：写入 {m['rows_written']:,} 行  墙钟 {wall}s  吞吐 {rps} 行/秒  "
            f"分片耗时合计 {m['shard_ms_total']} ms  {tail}{par}")