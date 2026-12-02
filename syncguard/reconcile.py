"""四层对账。

L1 提交状态   批次与全部分片是否 committed（防"看起来跑完"）
L2 行数       源端分片范围内行数 vs 目标端本批行数
L3 主键集合   源端主键多重集 vs 目标端全表主键多重集（能抓跨批次重复）
L4 内容指纹   目标端按业务列重算 md5，再与源端比对；同时校验 _row_hash 列没被绕过

设计取舍：L3/L4 用目标端全表口径而不是只算本批。
只算本批的话，"上一批已经写进去、这一批又写了一遍"这种重复永远看不见 ——
而那正是台账里 P-03/P-13 的原型。
"""
from __future__ import annotations

import datetime as _dt
import json
from collections import Counter

from syncguard import control
from syncguard.config import JobConfig
from syncguard.db import Db
from syncguard.load import row_hash

PASS, FAIL, WARN = "PASS", "FAIL", "WARN"


def _utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def reconcile(cfg: JobConfig, batch_id: str | None = None, write_report: bool = True) -> dict:
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    if not batch_id:
        b = control.latest_batch(tgt, cfg.name)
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
    layers.append({
        "layer": "L2_rowcount", "status": PASS if exp == got else FAIL,
        "detail": {"source_rows": exp, "target_rows": got, "diff": got - exp,
                   "scope": "batch" if cfg.tech_columns else "whole_table(无批次列)"},
    })

    # ---------- L3 主键集合（目标端全表口径） ----------
    key_sql = ", ".join(cfg.key)
    src_keys: Counter = Counter()
    for r in src.stream(f"SELECT {key_sql} FROM {st} WHERE {col} >= ? AND {col} <= ?", (lo, hi)):
        src_keys[tuple(r[c] for c in cfg.key)] += 1
    tgt_keys: Counter = Counter()
    for r in tgt.stream(f"SELECT {key_sql} FROM {t}"):
        tgt_keys[tuple(r[c] for c in cfg.key)] += 1

    only_src = src_keys - tgt_keys
    only_tgt = tgt_keys - src_keys
    dup_src = sum(v - 1 for v in src_keys.values() if v > 1)
    dup_tgt = sum(v - 1 for v in tgt_keys.values() if v > 1)
    ok3 = not only_src and not only_tgt and dup_tgt == 0
    layers.append({
        "layer": "L3_keyset", "status": PASS if ok3 else FAIL,
        "detail": {"source_keys": len(src_keys), "target_keys": len(tgt_keys),
                   "only_in_source": sum(only_src.values()),
                   "only_in_target": sum(only_tgt.values()),
                   "duplicate_keys_in_source": dup_src,
                   "duplicate_keys_in_target": dup_tgt,
                   "sample_only_source": [list(k) for k in list(only_src)[:3]],
                   "sample_only_target": [list(k) for k in list(only_tgt)[:3]]},
    })

    # ---------- L4 内容指纹（按目标端业务列重算，不信任 _row_hash） ----------
    col_sql = ", ".join(cols)
    src_h: Counter = Counter()
    for r in src.stream(f"SELECT {col_sql} FROM {st} WHERE {col} >= ? AND {col} <= ?", (lo, hi)):
        src_h[row_hash([r[c] for c in cols])] += 1

    tgt_h: Counter = Counter()
    hash_col_mismatch = 0
    scope = f"SELECT {col_sql}" + (", _row_hash" if cfg.tech_columns else "") + f" FROM {t}"
    for r in tgt.stream(scope):
        h = row_hash([r[c] for c in cols])
        tgt_h[h] += 1
        if cfg.tech_columns and r["_row_hash"] != h:
            hash_col_mismatch += 1

    miss = src_h - tgt_h
    extra = tgt_h - src_h
    ok4 = not miss and not extra and hash_col_mismatch == 0
    layers.append({
        "layer": "L4_fingerprint", "status": PASS if ok4 else FAIL,
        "detail": {"source_hashes": len(src_h), "target_hashes": len(tgt_h),
                   "missing_in_target": sum(miss.values()),
                   "extra_in_target": sum(extra.values()),
                   "recomputed_rows": sum(tgt_h.values()),
                   "hash_column_mismatch": hash_col_mismatch},
    })

    return _finish(cfg, batch_id, layers, write_report)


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