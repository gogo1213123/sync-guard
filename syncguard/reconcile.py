"""四层对账。

L1 提交状态   批次与全部分片是否 committed（防"看起来跑完"）
L2 行数       源端分片范围内行数 vs 目标端本批行数
L3 主键集合   两侧按主键排序后归并比对：缺失、多出、跨批次重复
L4 内容指纹   归并同一主键时按业务列重算 md5 比对，并校验 _row_hash 没被绕过

L3/L4 用目标端全表口径而不是只算本批 —— 只算本批的话，"上一批已经写进去、
这一批又写了一遍"这种重复永远看不见。

内存：v0.1 是两侧各建一个 Counter（O(n)）。v0.2 改成两侧 ORDER BY 主键后
流式归并，峰值只与"单个主键下的重复行数"有关，不随表大小线性增长。
"""
from __future__ import annotations

import datetime as _dt
import json
from collections import Counter

from syncguard import control
from syncguard.config import JobConfig
from syncguard.db import Db
from syncguard.load import row_hash
from syncguard.schema import has_first_batch_column

PASS, FAIL, WARN = "PASS", "FAIL", "WARN"

_TEXT_TYPES = ("text", "character varying", "character", "varchar",
               "char", "nchar", "nvarchar", "clob")


def _utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def reconcile(cfg: JobConfig, batch_id: str | None = None, write_report: bool = True) -> dict:
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    if not batch_id:
        b = control.latest_batch(tgt, cfg.name, owner=cfg.owner or None)
        if not b:
            raise RuntimeError("没有可对账的批次")
        batch_id = b["batch_id"]

    batch = control.get_batch(tgt, batch_id)
    if not batch:
        raise RuntimeError(f"批次不存在：{batch_id}")
    shards = control.list_shards(tgt, batch_id)
    t, st = cfg.target_table, cfg.source_table
    col, cols = cfg.shard_column, cfg.columns
    layers: list[dict] = []

    # ---------- L1 提交状态 ----------
    sm = control.shard_summary(tgt, batch_id)
    stuck = {k: sm.get(k, 0) for k in ("pending", "running", "data_committed", "failed") if sm.get(k)}
    ok1 = batch["status"] == "committed" and not stuck
    layers.append({
        "layer": "L1_commit", "status": PASS if ok1 else FAIL,
        "detail": {"batch_status": batch["status"], "shards_total": sm.get("total", 0),
                   "shards_committed": sm.get("committed", 0), "non_committed": stuck},
    })

    if not shards:
        layers.append({"layer": "L2_rowcount", "status": FAIL,
                       "detail": {"reason": "批次没有分片记录（源端为空或未规划）"}})
        return _finish(cfg, batch_id, layers, write_report)

    lo = min(s["lo"] for s in shards)
    hi = max(s["hi"] for s in shards)

    # ---------- L2 行数 ----------
    exp = 0
    for s in shards:
        exp += src.scalar(
            f"SELECT COUNT(*) FROM {st} WHERE {col} >= ? AND {col} <= ?", (s["lo"], s["hi"])
        ) or 0
    if cfg.tech_columns:
        got = tgt.scalar(f"SELECT COUNT(*) FROM {t} WHERE _batch_id=?", (batch_id,)) or 0
    else:
        got = tgt.scalar(f"SELECT COUNT(*) FROM {t}") or 0
    l2 = {"source_rows": exp, "target_rows": got, "diff": got - exp,
          "scope": "batch" if cfg.tech_columns else "whole_table(无批次列)"}
    if cfg.tech_columns and has_first_batch_column(tgt, t):
        # v3.0.1：本批「首次写进来」的行现在还剩多少（被更晚批次覆盖 ≠ 没写进来）
        l2["first_batch_rows"] = tgt.scalar(
            f"SELECT COUNT(*) FROM {t} WHERE _first_batch_id=?", (batch_id,)) or 0
    layers.append({"layer": "L2_rowcount", "status": PASS if exp == got else FAIL, "detail": l2})

    # ---------- L3 + L4：一次按主键归并（两侧都流式、有序） ----------
    m = _merge_compare(src, tgt, cfg, st, t, lo, hi)

    ok3 = (m["only_in_source"] == 0 and m["only_in_target"] == 0
           and m["duplicate_keys_in_target"] == 0)
    layers.append({
        "layer": "L3_keyset", "status": PASS if ok3 else FAIL,
        "detail": {"source_keys": m["source_keys"], "target_keys": m["target_keys"],
                   "only_in_source": m["only_in_source"],
                   "only_in_target": m["only_in_target"],
                   "duplicate_keys_in_source": m["duplicate_keys_in_source"],
                   "duplicate_keys_in_target": m["duplicate_keys_in_target"],
                   "sample_only_source": m["sample_only_source"],
                   "sample_only_target": m["sample_only_target"]},
    })

    ok4 = (m["only_in_source"] == 0 and m["only_in_target"] == 0
           and m["content_mismatch"] == 0 and m["hash_column_mismatch"] == 0)
    layers.append({
        "layer": "L4_fingerprint", "status": PASS if ok4 else FAIL,
        "detail": {"source_hashes": m["source_rows"],
                   "target_hashes": m["target_rows"],
                   "missing_in_target": m["only_in_source"],
                   "extra_in_target": m["only_in_target"],
                   "content_mismatch": m["content_mismatch"],
                   "recomputed_rows": m["target_rows"],
                   "hash_column_mismatch": m["hash_column_mismatch"],
                   "note": "source_hashes/target_hashes 自 v0.2 起表示参与归并的行数，"
                           "不再是去重后的哈希个数"},
    })

    return _finish(cfg, batch_id, layers, write_report)


# =====================================================================
# 按主键归并比对
# =====================================================================

def _merge_compare(src: Db, tgt: Db, cfg: JobConfig, st: str, t: str, lo, hi) -> dict:
    keys, cols, tech = cfg.key, cfg.columns, cfg.tech_columns
    mapping = getattr(cfg, "mapping", None)
    if mapping is not None:            # 映射作业：源端只取映射引用的列，读出来再转换
        sel_src = ", ".join(mapping.source_columns())
    else:
        sel_src = ", ".join(keys + cols)
    sel_tgt = ", ".join(keys + cols + (["_row_hash"] if tech else []))

    for db, table, label in ((src, st, "源端"), (tgt, t, "目标端")):
        nulls = db.scalar(
            f"SELECT COUNT(*) FROM {table} WHERE " + " OR ".join(f"{k} IS NULL" for k in keys)
        ) or 0
        if nulls:
            raise RuntimeError(f"{label}主键存在 NULL（{nulls} 行），无法按主键归并比对")

    src_sql = (f"SELECT {sel_src} FROM {st} "
               f"WHERE {cfg.shard_column} >= ? AND {cfg.shard_column} <= ? "
               f"ORDER BY {_order_expr(src, st, keys)}")
    tgt_sql = f"SELECT {sel_tgt} FROM {t} ORDER BY {_order_expr(tgt, t, keys)}"

    m = {"source_rows": 0, "target_rows": 0, "source_keys": 0, "target_keys": 0,
         "only_in_source": 0, "only_in_target": 0,
         "duplicate_keys_in_source": 0, "duplicate_keys_in_target": 0,
         "content_mismatch": 0, "hash_column_mismatch": 0,
         "sample_only_source": [], "sample_only_target": []}

    src_iter = src.stream(src_sql, (lo, hi))
    if mapping is not None:
        src_iter = (mapping.transform_row(r) for r in src_iter)
    sg = _grouped(src_iter, keys)
    tg = _grouped(tgt.stream(tgt_sql), keys)
    s, g = next(sg, None), next(tg, None)

    while s is not None or g is not None:
        if g is None or (s is not None and s[0] < g[0]):
            k, rows = s
            m["source_rows"] += len(rows)
            m["source_keys"] += 1
            m["only_in_source"] += len(rows)
            if len(m["sample_only_source"]) < 3:
                m["sample_only_source"].append(list(k))
            s = next(sg, None)
            continue
        if s is None or (g is not None and g[0] < s[0]):
            k, rows = g
            m["target_rows"] += len(rows)
            m["target_keys"] += 1
            m["only_in_target"] += len(rows)
            m["hash_column_mismatch"] += _hash_col_mismatch(rows, cols, tech)
            if len(m["sample_only_target"]) < 3:
                m["sample_only_target"].append(list(k))
            g = next(tg, None)
            continue

        srows, grows = s[1], g[1]
        m["source_rows"] += len(srows)
        m["target_rows"] += len(grows)
        m["source_keys"] += 1
        m["target_keys"] += 1
        if len(srows) > 1:
            m["duplicate_keys_in_source"] += len(srows) - 1
        if len(grows) > 1:
            m["duplicate_keys_in_target"] += len(grows) - 1
        if len(srows) > len(grows):
            m["only_in_source"] += len(srows) - len(grows)
        elif len(grows) > len(srows):
            m["only_in_target"] += len(grows) - len(srows)

        sc = Counter(row_hash([r[c] for c in cols]) for r in srows)
        tc = Counter(row_hash([r[c] for c in cols]) for r in grows)
        m["content_mismatch"] += sum((sc - tc).values())
        m["hash_column_mismatch"] += _hash_col_mismatch(grows, cols, tech)
        s, g = next(sg, None), next(tg, None)

    return m


def _grouped(rows, keys):
    """把已按主键排序的行流，切成 (key_tuple, [rows]) 组。"""
    cur, buf = None, None
    for r in rows:
        k = tuple(r[c] for c in keys)
        if buf is None:
            cur, buf = k, [r]
        elif k == cur:
            buf.append(r)
        else:
            yield cur, buf
            cur, buf = k, [r]
    if buf is not None:
        yield cur, buf


def _hash_col_mismatch(rows, cols, tech) -> int:
    if not tech:
        return 0
    return sum(1 for r in rows if r.get("_row_hash") != row_hash([r[c] for c in cols]))


def _column_types(db: Db, table: str) -> dict:
    try:
        rows = db.rows(
            "SELECT column_name AS c, data_type AS t FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ?", (table,))
        return {r["c"]: (r["t"] or "") for r in rows}
    except Exception:
        return {}


def _order_expr(db: Db, table: str, cols: list[str]) -> str:
    """文本主键在 PG 上用 C collation，保证两侧归并顺序一致。"""
    types = _column_types(db, table)
    parts = []
    for c in cols:
        t = (types.get(c) or "").lower()
        if any(x in t for x in _TEXT_TYPES):
            parts.append(f'{c} COLLATE "C"')
        else:
            parts.append(c)
    return ", ".join(parts)


def _finish(cfg: JobConfig, batch_id: str, layers: list[dict], write_report: bool) -> dict:
    res = {
        "job": cfg.name, "batch_id": batch_id, "checked_at": _utcnow(),
        "passed": all(l["status"] != FAIL for l in layers),
        "layers": layers,
    }
    if write_report:
        p = cfg.run_path(batch_id, "recon.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2, default=str)
        with open(cfg.run_path("latest_recon.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2, default=str)
    try:
        tgt = Db(cfg.target_dsn)
        control.save_recon(tgt, batch_id, layers)
    except Exception:
        pass
    return res


def report_lines(res: dict) -> list[str]:
    out = [f"批次 {res['batch_id']}  对账结果：{'通过' if res['passed'] else '不通过'}"]
    for l in res["layers"]:
        d = l["detail"]
        brief = ", ".join(f"{k}={v}" for k, v in d.items() if not isinstance(v, (list, dict)))
        out.append(f"  {l['status']:<4} {l['layer']:<16} {brief}")
    return out