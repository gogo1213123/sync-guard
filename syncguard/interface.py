"""接口质量校验：对源端（接口层）表做体检（架构图：数据质量管理 → 接口质量校验）。

在数据进数仓之前先看源表：
    I1 源表行数 > 0        （空表会在跑批时熔断）
    I2 主键非空
    I3 主键唯一
    I4 时间列有值          （时间列 = 列名里带 time 的第一列）
    I5 各列空值率          （只给数，不判定）
"""
from __future__ import annotations

from syncguard.db import Db


def check(cfg) -> dict:
    """对 cfg.source_table 做体检。返回 {checks:[{id,name,status,detail}], null_rates, passed}。"""
    src = Db(cfg.source_dsn)
    checks: list[dict] = []
    null_rates: list[dict] = []
    total = 0
    time_col = ""
    time_max = None
    try:
        try:
            total = src.scalar(f"SELECT COUNT(*) FROM {cfg.source_table}") or 0
        except Exception as e:
            return {"job": cfg.name, "table": cfg.source_table, "checked_rows": 0,
                    "checks": [{"id": "I1", "name": "源表存在", "status": "FAIL",
                                "detail": f"{type(e).__name__}: {e}"}],
                    "null_rates": [], "passed": False}

        checks.append({"id": "I1", "name": "源表行数",
                       "status": "PASS" if total > 0 else "FAIL",
                       "detail": f"{total} 行" + ("" if total else "（空表会在跑批时熔断）")})

        keys = list(cfg.key or [])
        if keys:
            cond = " OR ".join(f"{k} IS NULL" for k in keys)
            nulls = src.scalar(f"SELECT COUNT(*) FROM {cfg.source_table} WHERE {cond}") or 0
            checks.append({"id": "I2", "name": "主键非空",
                           "status": "PASS" if nulls == 0 else "FAIL",
                           "detail": f"主键 ({', '.join(keys)}) 空值 {nulls} 行"})
            c2 = ", ".join(keys)
            dup = src.scalar(
                f"SELECT COUNT(*) FROM (SELECT {c2} FROM {cfg.source_table} "
                f"GROUP BY {c2} HAVING COUNT(*) > 1) x") or 0
            checks.append({"id": "I3", "name": "主键唯一",
                           "status": "PASS" if dup == 0 else "FAIL",
                           "detail": f"主键重复 {dup} 组"})

        cols = list(cfg.columns or [])
        tcols = [c for c in cols if "time" in c.lower()]
        if tcols:
            time_col = tcols[0]
            try:
                time_max = src.scalar(f"SELECT MAX({time_col}) FROM {cfg.source_table}")
            except Exception:
                time_max = None
            checks.append({"id": "I4", "name": f"时间列有值（{time_col}）",
                           "status": "PASS" if time_max not in (None, "") else "FAIL",
                           "detail": f"最新 {time_max}" if time_max else "时间列全空"})

        if total:
            for c in cols:
                n_null = src.scalar(
                    f"SELECT COUNT(*) FROM {cfg.source_table} WHERE {c} IS NULL") or 0
                null_rates.append({"column": c, "null_rate": round(n_null / total * 100, 2)})
            null_rates.sort(key=lambda x: -x["null_rate"])
    finally:
        src.close()

    passed = all(c["status"] != "FAIL" for c in checks)
    return {"job": cfg.name, "table": cfg.source_table, "checked_rows": total,
            "checks": checks, "null_rates": null_rates, "passed": passed}
