"""配置化数据质量规则：非空率 / 值域 / 数值范围 / 唯一性。

和码表校验的分工：
  standards  —— 码值本身合不合国标（GB/T 2261.1、GB/T 2260 …）
  quality    —— 数据本身合不合业务规则（缺失率、值域、范围、重复）
两者都过才谈得上"数据可用"；只过跑批只说明"没丢没重"。
"""
from __future__ import annotations

from syncguard import control
from syncguard.config import JobConfig
from syncguard.db import Db

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


def _where(where: str, extra: str) -> str:
    if not extra:
        return where
    return (where + " AND " + extra) if where else (" WHERE " + extra)


def _samples(db: Db, table: str, where: str, params, expr: str, limit: int = 3) -> list:
    rows = db.rows(f"SELECT DISTINCT {expr} AS v FROM {table}{where} LIMIT {limit}", params)
    return [r["v"] for r in rows]


def _run_rule(db: Db, table: str, where: str, params, total: int, rule: dict) -> dict:
    rid, kind = rule["id"], rule["type"]
    col = rule.get("column")
    desc = rule.get("desc") or f"{kind} {col or rule.get('columns')}"
    failed, detail = 0, {}

    if kind == "not_null":
        cond = f"{col} IS NULL"
        failed = db.scalar(f"SELECT COUNT(*) FROM {table}{_where(where, cond)}", params) or 0
        rate = (failed / total) if total else 0.0
        limit = float(rule.get("max_null_rate", 0.0))
        ok = rate <= limit
        detail = {"column": col, "null_rows": failed, "null_rate": round(rate, 6),
                  "max_null_rate": limit}

    elif kind == "domain":
        allowed = list(rule["allowed"])
        marks = ", ".join(["?"] * len(allowed))
        cond = f"{col} IS NOT NULL AND {col} NOT IN ({marks})"
        args = tuple(params) + tuple(allowed)
        failed = db.scalar(f"SELECT COUNT(*) FROM {table}{_where(where, cond)}", args) or 0
        ok = failed == 0
        detail = {"column": col, "allowed": allowed, "failed_rows": failed}
        if failed:
            detail["sample"] = _samples(db, table, _where(where, cond), args, col)

    elif kind == "range":
        conds, vals = [], []
        if rule.get("min") is not None:
            conds.append(f"{col} < ?")
            vals.append(rule["min"])
        if rule.get("max") is not None:
            conds.append(f"{col} > ?")
            vals.append(rule["max"])
        cond = "(" + " OR ".join(conds) + ")"
        args = tuple(params) + tuple(vals)
        failed = db.scalar(f"SELECT COUNT(*) FROM {table}{_where(where, cond)}", args) or 0
        ok = failed == 0
        detail = {"column": col, "min": rule.get("min"), "max": rule.get("max"),
                  "failed_rows": failed}
        if failed:
            detail["sample"] = _samples(db, table, _where(where, cond), args, col)

    elif kind == "unique":
        cols = list(rule.get("columns") or [col])
        c = ", ".join(cols)
        failed = db.scalar(
            f"SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) AS n FROM {table}{where} "
            f"GROUP BY {c} HAVING COUNT(*) > 1) d", params) or 0
        ok = failed == 0
        detail = {"columns": cols, "duplicate_rows": failed}

    else:
        raise ValueError(f"规则 {rid}: 不支持的 type={kind}")

    status = PASS if ok else FAIL
    if not ok and str(rule.get("severity", "fail")).lower() == "warn":
        status = WARN

    return {"rule_id": rid, "type": kind, "desc": desc, "status": status,
            "severity": rule.get("severity", "fail"),
            "checked_rows": total, "failed_rows": failed, "detail": detail}


def check(cfg: JobConfig, batch_id: str | None = None, write: bool = True) -> dict:
    rules = cfg.quality_rules or []
    if not rules:
        return {"job": cfg.name, "batch_id": batch_id, "checked_rows": 0, "rules": [],
                "summary": {"pass": 0, "warn": 0, "fail": 0}, "passed": None,
                "message": "未配置质量规则（在 jobs/*.yaml 里加 quality.rules）"}

    tgt = Db(cfg.target_dsn)
    control.ensure_control(tgt)
    t = cfg.target_table
    where, params = "", ()
    if batch_id and cfg.tech_columns:
        where, params = " WHERE _batch_id=?", (batch_id,)
    total = tgt.scalar(f"SELECT COUNT(*) FROM {t}{where}", params) or 0

    results = [_run_rule(tgt, t, where, params, total, r) for r in rules]
    summary = {"pass": sum(1 for r in results if r["status"] == PASS),
               "warn": sum(1 for r in results if r["status"] == WARN),
               "fail": sum(1 for r in results if r["status"] == FAIL)}
    res = {"job": cfg.name, "batch_id": batch_id, "checked_rows": total,
           "rules": results, "summary": summary, "passed": summary["fail"] == 0}
    if write:
        control.save_quality(tgt, batch_id or "", results)
    return res


def report_lines(res: dict) -> list[str]:
    if not res["rules"]:
        return [res["message"]]
    scope = f"，批次 {res['batch_id']}" if res["batch_id"] else "，全表口径"
    out = [f"质量规则：{res['job']}（检查 {res['checked_rows']} 行{scope}）"]
    for r in res["rules"]:
        brief = ", ".join(f"{k}={v}" for k, v in r["detail"].items()
                          if not isinstance(v, (list, dict)))
        out.append(f"  {r['status']:<4} {r['rule_id']:<18} {r['desc']}  {brief}")
    s = res["summary"]
    out.append(f"结论：{'通过' if res['passed'] else '不通过'}"
               f"（PASS {s['pass']} / WARN {s['warn']} / FAIL {s['fail']}）")
    return out