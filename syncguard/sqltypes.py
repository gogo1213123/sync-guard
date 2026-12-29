"""数据类型 → SQL 类型的小工具（聚合作业 / 融合作业用）。"""
from __future__ import annotations


def sql_type(dtype: str) -> str:
    dt = (dtype or "").strip().lower()
    if dt in ("numeric", "number", "float", "decimal", "real"):
        return "DOUBLE PRECISION"
    if dt in ("int", "integer", "bigint"):
        return "BIGINT"
    return "TEXT"
