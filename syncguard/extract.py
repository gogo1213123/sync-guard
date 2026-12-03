"""抽取：分片规划 + 分页读取。

两条分页路线刻意都实现，用来对比：
- keyset:  WHERE shard_col > :last ORDER BY shard_col LIMIT n   —— 边界锚在唯一列上，可重跑
- offset:  ORDER BY visit_time LIMIT n OFFSET m                 —— 源端有并发写入时窗口会漂移
"""
from __future__ import annotations

from syncguard.config import JobConfig
from syncguard.db import Db


def plan_shards(db: Db, cfg: JobConfig) -> list[dict]:
    """按 shard_column 的整数区间切分。空表返回空列表（由调用方决定是否熔断）。"""
    col = cfg.shard_column
    bounds = db.one(f"SELECT MIN({col}) AS mn, MAX({col}) AS mx FROM {cfg.source_table}")
    if not bounds or bounds["mn"] is None:
        return []
    lo, mx = int(bounds["mn"]), int(bounds["mx"])
    out, no = [], 1
    while lo <= mx:
        hi = min(lo + cfg.shard_size - 1, mx)
        out.append({"shard_no": no, "lo": lo, "hi": hi})
        lo = hi + 1
        no += 1
    return out


def iter_rows(db: Db, cfg: JobConfig, shard: dict, on_page=None):
    """逐页产出数据行。on_page(page_no, shard_no) 用于故障注入。"""
    col = cfg.shard_column
    mapping = getattr(cfg, "mapping", None)
    select = ", ".join(mapping.source_columns() if mapping else cfg.columns)
    table = cfg.source_table
    lo, hi = int(shard["lo"]), int(shard["hi"])

    if cfg.page_mode == "keyset":
        last = lo - 1
        page = 0
        while True:
            rows = db.rows(
                f"SELECT {select} FROM {table} "
                f"WHERE {col} > ? AND {col} <= ? ORDER BY {col} LIMIT ?",
                (last, hi, cfg.page_size),
            )
            if not rows:
                return
            last = int(rows[-1][col])
            page += 1
            if mapping:
                rows = [mapping.transform_row(r) for r in rows]
            yield rows
            if on_page:
                on_page(page, shard["shard_no"])
    else:
        offset = 0
        page = 0
        while True:
            rows = db.rows(
                f"SELECT {select} FROM {table} "
                f"WHERE {col} >= ? AND {col} <= ? ORDER BY visit_time, row_id LIMIT ? OFFSET ?",
                (lo, hi, cfg.page_size, offset),
            )
            if not rows:
                return
            offset += len(rows)
            page += 1
            if mapping:
                rows = [mapping.transform_row(r) for r in rows]
            yield rows
            if on_page:
                on_page(page, shard["shard_no"])