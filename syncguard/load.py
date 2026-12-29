"""写入：批次列 + 幂等 UPSERT / 追加 INSERT + 行级内容指纹 + 覆盖前镜像。"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Callable

from syncguard.config import JobConfig
from syncguard.db import Db

BEFORE_IMAGE_TABLE = "ctl_before_image"
CAPTURE_CHUNK = 300       # 每次按主键回查的行数，避免单条语句绑定过多参数


def _canon(v):
    if v is None:
        return None
    if isinstance(v, Decimal):
        # PG 的 numeric 读出来是 Decimal，统一成定点字符串（123.40 而不是 123.4）
        return format(v, "f")
    if isinstance(v, float):
        # 浮点数统一到 6 位，避免跨驱动表示差异
        return round(v, 6)
    return v


def row_hash(values: list) -> str:
    payload = json.dumps([_canon(v) for v in values], ensure_ascii=False,
                         separators=(",", ":"), default=str)
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def key_json(values) -> str:
    return json.dumps([_canon(v) for v in values], ensure_ascii=False,
                      separators=(",", ":"), default=str)


def _capture_before_images(db: Db, cfg: JobConfig, rows: list[dict],
                           batch_id: str, shard_no: int, captured_at: str) -> int:
    """把本次 UPSERT 将要覆盖的旧行整行存进 ctl_before_image。

    必须在分片写事务内调用：抓取与覆盖要么一起提交，要么一起回滚。
    """
    if not rows:
        return 0
    nk = len(cfg.key)
    payload = []
    for i in range(0, len(rows), CAPTURE_CHUNK):
        chunk = rows[i:i + CAPTURE_CHUNK]
        if nk == 1:
            where = f"{cfg.key[0]} IN ({', '.join(['?'] * len(chunk))})"
            params = [r[cfg.key[0]] for r in chunk]
        else:
            marks = "(" + ", ".join(["?"] * nk) + ")"
            where = f"({', '.join(cfg.key)}) IN ({', '.join([marks] * len(chunk))})"
            params = [r[k] for r in chunk for k in cfg.key]
        for r in db.rows(f"SELECT * FROM {cfg.target_table} WHERE {where}", params):
            payload.append((
                batch_id, shard_no, cfg.target_table,
                key_json([r[c] for c in cfg.key]),
                json.dumps({c: _canon(v) for c, v in r.items()},
                           ensure_ascii=False, separators=(",", ":"), default=str),
                captured_at,
            ))
    if not payload:
        return 0
    db.executemany(
        f"INSERT INTO {BEFORE_IMAGE_TABLE}"
        "(batch_id, shard_no, table_name, key_json, row_json, captured_at) "
        "VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING",
        payload,
    )
    return len(payload)


def build_writer(cfg: JobConfig) -> Callable:
    cols = cfg.columns + cfg.tech_cols
    prefix = f"INSERT INTO {cfg.target_table} ({', '.join(cols)})"
    suffix = ""
    if cfg.write_mode == "upsert":
        # v3.0.1：_first_batch_id 记「首次写入这一行的批次」，冲突覆盖时不能改（否则上一批的归属就"消失"了）。
        # _batch_id 仍是「最后一次写入的批次」——对账 / 回滚 / 审计按它算「现在归谁」。
        updates = [c for c in cols if c not in cfg.key and c != "_first_batch_id"]
        set_sql = ", ".join(f"{c}=excluded.{c}" for c in updates)
        suffix = f"ON CONFLICT ({', '.join(cfg.key)}) DO UPDATE SET {set_sql}"
    ncols = len(cols)
    # 只有"会覆盖已有行"且"有批次列"时才需要前镜像
    capture = cfg.write_mode == "upsert" and cfg.tech_columns

    def write(db: Db, rows: list[dict], batch_id: str, shard_no: int, loaded_at: str) -> int:
        if not rows:
            return 0
        if capture:
            _capture_before_images(db, cfg, rows, batch_id, shard_no, loaded_at)
        payload = []
        for r in rows:
            base = [r[c] for c in cfg.columns]
            if cfg.tech_columns:
                # 列顺序 = cfg.tech_cols：_batch_id, _first_batch_id, _shard_no, _row_hash, _loaded_at
                payload.append(base + [batch_id, batch_id, shard_no, row_hash(base), loaded_at])
            else:
                payload.append(base)
        return db.bulk_write(prefix, suffix, ncols, payload)

    return write