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


def _keyset_cursor(cfg: JobConfig, select: str) -> list[str]:
    """keyset 游标列：分片列 + 业务主键（只保留 select 里真取到了的列）。

    v2.0.1：分片列不唯一时（批次号、日期序号、枚举值），只用分片列做游标会丢行：
    同一取值组正好被 LIMIT 切开时，下一页 `> last` 会把整组剩下的行跳过。
    """
    cols = [cfg.shard_column]
    for k in cfg.key:
        if k not in cols:
            cols.append(k)
    available = {c.strip() for c in select.split(",")}
    return [c for c in cols if c in available] or [cfg.shard_column]

def iter_rows(db: Db, cfg: JobConfig, shard: dict, on_page=None):
    """逐页产出数据行。on_page(page_no, shard_no) 用于故障注入。"""
    col = cfg.shard_column
    mapping = getattr(cfg, "mapping", None)
    select = ", ".join(mapping.source_columns() if mapping else cfg.columns)
    table = cfg.source_table
    lo, hi = int(shard["lo"]), int(shard["hi"])

    if cfg.page_mode == "keyset":
        # v2.0.1：游标从「只看分片列」改成「(分片列, 业务主键) 复合游标」。
        # 边界落在一行上而不是一个值上，同值组被 LIMIT 切开也不会丢行。
        cursor = _keyset_cursor(cfg, select)
        order = ", ".join(cursor)
        last = None
        page = 0
        while True:
            if last is None:
                where, args = f"{col} > ? AND {col} <= ?", (lo - 1, hi)
            else:
                marks = ", ".join(["?"] * len(cursor))
                where = f"({order}) > ({marks}) AND {col} <= ?"
                args = tuple(last) + (hi,)
            rows = db.rows(
                f"SELECT {select} FROM {table} "
                f"WHERE {where} ORDER BY {order} LIMIT ?",
                tuple(args) + (cfg.page_size,),
            )
            if not rows:
                return
            last = tuple(rows[-1][c] for c in cursor)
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