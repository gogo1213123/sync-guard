"""安全管理：数据分级分类 + 脱敏（架构图：数据管理 → 安全管理 → 信息安全分级分类 / 隐私信息保护）。

分级 4 级（自上而下）：
    L4 极敏感  个人标识（患者主索引 / 手机号 / 证件号）—— 默认脱敏
    L3 敏感    个人信息 / 医疗诊断 —— 展示脱敏
    L2 内部    业务数据（就诊 / 诊断编码 / 金额 / 时间 …）
    L1 公开    技术列 / 编号列

分级完全靠**列名规则**（不读业务数据）；命中不了的一律 L2 内部。
脱敏只给样例（masked sample），不返回原值。
"""
from __future__ import annotations

from syncguard.db import Db

LEVELS = [
    ("L1", "公开", "可公开字段（技术列 / 编号列）"),
    ("L2", "内部", "内部业务数据，不对外"),
    ("L3", "敏感", "敏感信息（个人 / 医疗诊断），展示脱敏"),
    ("L4", "极敏感", "个人标识（患者主索引等），默认脱敏、禁止明文导出"),
]

# 顺序即优先级：先匹配的先赢
RULES = [
    (("patient_key", "patient_id", "empi", "id_card", "idcard", "phone", "mobile", "cert_no"),
     "L4", "个人标识", True),
    (("doctor_hash", "doctor", "patient_name", "person_name"),
     "L3", "个人信息", True),
    (("diag_name", "diagnosis", "diagnose"),
     "L3", "医疗诊断", True),
    (("_batch_id", "_first_batch_id", "_shard_no", "_row_hash", "_loaded_at", "row_id"),
     "L1", "技术列", False),
]
DEFAULT = ("L2", "业务数据", False)

_LEVEL_NAME = {c: n for c, n, _ in LEVELS}
_LEVEL_DESC = {c: d for c, _, d in LEVELS}
_ORDER = {c: i for i, (c, _, _) in enumerate(LEVELS)}


def classify_column(name: str) -> dict:
    low = (name or "").lower()
    level, category, mask = DEFAULT
    for keys, lv, cat, mk in RULES:
        if any(k in low for k in keys):
            level, category, mask = lv, cat, mk
            break
    return {"column": name, "level": level, "level_name": _LEVEL_NAME[level],
            "level_desc": _LEVEL_DESC[level], "category": category, "mask": mask}


def classify_columns(columns: list[str]) -> list[dict]:
    """按级别从高到低排序（L4 在最前）。"""
    items = [classify_column(c) for c in columns]
    items.sort(key=lambda x: -_ORDER.get(x["level"], 0))
    return items


def mask_value(column: str, value):
    """脱敏后的展示值 —— 不返回原值。"""
    if value is None:
        return None
    s = str(value)
    if not s:
        return ""
    low = (column or "").lower()
    if "hash" in low:
        return (s[:4] + "****") if len(s) > 4 else "****"
    if "name" in low:
        return (s[0] + "***") if len(s) > 1 else "***"
    if len(s) > 2:
        return s[:2] + "****"
    return "***"


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def masked_samples(dsn: str, table: str, cols: list[dict], limit: int = 2) -> dict:
    """脱敏样例：{列名: [脱敏值, ...]}，只给 mask=True 的列；取不到就返回空。"""
    sens = [c for c in cols if c.get("mask")]
    if not sens:
        return {}
    db = Db(dsn)
    try:
        names = ", ".join(_q(c["column"]) for c in sens)
        rows = db.rows(f"SELECT {names} FROM {table} LIMIT {int(limit)}")
    except Exception:
        return {}
    finally:
        db.close()
    return {c["column"]: [mask_value(c["column"], r.get(c["column"])) for r in rows]
            for c in sens}
