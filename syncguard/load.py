"""写入：批次列 + 幂等 UPSERT / 追加 INSERT + 行级内容指纹。"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Callable

from syncguard.config import JobConfig
from syncguard.db import Db


def _canon(v):
    if v is None:
        return None
    if isinstance(v, Decimal):
        # PG 的 numeric 读出来是 Decimal，统一成定点字符串（123.40 而不是 123.4）
        return format(v, "f")
    if isinstance(v, float):
        # SQLite 侧金额是浮点，统一到 6 位
        return round(v, 6)
    return v


def row_hash(values: list) -> str:
    payload = json.dumps([_canon(v) for v in values], ensure_ascii=False,
                         separators=(",", ":"), default=str)
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def build_writer(cfg: JobConfig) -> Callable:
    cols = cfg.columns + cfg.tech_cols
    prefix = f"INSERT INTO {cfg.target_table} ({', '.join(cols)})"
    suffix = ""
    if cfg.write_mode == "upsert":
        updates = [c for c in cols if c not in cfg.key]
        set_sql = ", ".join(f"{c}=excluded.{c}" for c in updates)
        suffix = f"ON CONFLICT ({', '.join(cfg.key)}) DO UPDATE SET {set_sql}"
    ncols = len(cols)

    def write(db: Db, rows: list[dict], batch_id: str, shard_no: int, loaded_at: str) -> int:
        payload = []
        for r in rows:
            base = [r[c] for c in cfg.columns]
            if cfg.tech_columns:
                payload.append(base + [batch_id, shard_no, row_hash(base), loaded_at])
            else:
                payload.append(base)
        return db.bulk_write(prefix, suffix, ncols, payload)

    return write