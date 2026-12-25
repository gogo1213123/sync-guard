"""标准表目录：两份 Word 采集目录（核心数据集 V1.3 / 全民健康采集目录）→ 标准字段清单。

用途
----
1. 字段映射设计器（网页拖拽）的「目标字段」来源；
2. 按 字段名 / 中文名 相似度做自动匹配候选（auto_match），给拖拽省事 —— 这里是规则 + 字符串相似度，
   不是训练出来的模型；以后要换模型，只改 auto_match 内部即可，接口不变。

存储
----
``SYNCGUARD_HOME/std_tables.json``（仓库外）—— 文档内容属于内部资料，不提交到公开仓库；
仓库里只有解析/导入的工具。

导入
----
    python -m syncguard spec --do import --file 核心数据集.docx --file 全民健康.txt
支持 .docx 原件，也支持 ``_docx`` 里那种文本导出（``[[TABLE n rows=m]]`` + ``| a | b |``）。
"""
from __future__ import annotations

import difflib
import json
import os
import re
import time

from syncguard import spec as sp
from syncguard.connstore import home_dir

SOURCE_NAMES = {
    "hexin": "广东省智慧健康核心数据集 V1.3",
    "quanmin": "广东省全民健康数据采集目录",
}


def catalog_path() -> str:
    return os.path.join(home_dir(), "std_tables.json")


def load_catalog() -> dict:
    p = catalog_path()
    if not os.path.exists(p):
        return {"imported_at": "", "sources": [], "tables": []}
    with open(p, "r", encoding="utf-8") as f:
        doc = json.load(f) or {}
    doc.setdefault("imported_at", "")
    doc.setdefault("sources", [])
    doc.setdefault("tables", [])
    return doc


def save_catalog(doc: dict) -> None:
    p = catalog_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)


def _map_type(pg_type: str) -> str:
    """文档推出的 PG 类型 → 映射规格允许的 type（mapping.ALLOWED_TYPES）。"""
    t = (pg_type or "").lower()
    if t == "date":
        return "date"
    if t.startswith("timestamp"):
        return "timestamp"
    if t.startswith("numeric"):
        s = 0
        if "," in t:
            try:
                s = int(t.split(",", 1)[1].rstrip(")"))
            except ValueError:
                s = 0
        return "numeric(12,2)" if s == 2 else "numeric(18,4)"
    return "text"


def _field_dict(f: sp.Field) -> dict:
    pg_type = sp.sql_type(f, "pg")
    return {
        "code": f.code,
        "name": f.name,
        "raw_type": f.raw_type,
        "raw_len": f.raw_len,
        "pg_type": pg_type,
        "map_type": _map_type(pg_type),
        "required": bool(f.required),
        "pk": bool(f.pk),
        "note": f.note,
        "values": f.values,
    }


def import_files(paths: list[str]) -> dict:
    """解析若干 .docx / .txt 导出 → 覆盖写 std_tables.json，返回摘要。"""
    tables: list[dict] = []
    seen: set[str] = set()
    sources: list[dict] = []
    for path in paths:
        if not os.path.exists(path):
            raise FileNotFoundError(f"文件不存在：{path}")
        cat = sp.parse_dump(path) if path.lower().endswith(".txt") else sp.parse_docx(path)
        kind = cat.datasets[0].layout if cat.datasets else ""
        sources.append({
            "file": os.path.basename(path),
            "kind": kind,
            "name": SOURCE_NAMES.get(kind, kind or "未知版式"),
            "tables": len(cat.datasets),
            "fields": sum(len(d.fields) for d in cat.datasets),
        })
        for ds in cat.datasets:
            if ds.table in seen:
                continue
            seen.add(ds.table)
            tables.append({
                "table": ds.table,
                "title": ds.title,
                "section": ds.section,
                "doc_table": ds.doc_table,
                "kind": ds.layout,
                "source": SOURCE_NAMES.get(ds.layout, ds.layout),
                "pk": [f.code for f in ds.pk_fields],
                "fields": [_field_dict(f) for f in ds.fields],
            })
    doc = {
        "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sources": sources,
        "tables": tables,
    }
    save_catalog(doc)
    return doc


def summarize(doc: dict | None = None) -> dict:
    """列表用摘要（不带 fields 明细）。"""
    doc = doc or load_catalog()
    return {
        "imported_at": doc.get("imported_at", ""),
        "sources": doc.get("sources", []),
        "items": [{
            "table": t["table"],
            "title": t.get("title", ""),
            "source": t.get("source", ""),
            "kind": t.get("kind", ""),
            "pk": t.get("pk") or [],
            "field_count": len(t.get("fields") or []),
            "required_count": sum(1 for f in t.get("fields") or [] if f.get("required")),
        } for t in doc.get("tables", [])],
    }


def get_table(name: str) -> dict | None:
    name = (name or "").strip()
    if not name:
        return None
    for t in load_catalog().get("tables", []):
        if t.get("table") == name:
            return t
    for t in load_catalog().get("tables", []):
        if str(t.get("title") or "") == name:
            return t
    return None


# ------------------------------------------------------------------ 自动匹配
def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(s or "").lower())


def _tokens(s: str) -> list[str]:
    return [x for x in re.split(r"[^0-9a-zA-Z\u4e00-\u9fff]+", str(s or "").lower()) if x]


def _family(t: str) -> str:
    t = str(t or "").lower()
    if "bool" in t:
        return "bool"
    if "date" in t or "time" in t:
        return "date"
    if "int" in t or "num" in t or "decimal" in t or "real" in t or "double" in t:
        return "num"
    if "char" in t or "text" in t or "string" in t or t == "s1":
        return "text"
    return ""


_GENERIC_TOKENS = {"code", "name", "id", "no", "num", "time", "date", "type", "flag",
                   "status", "mark", "info", "key", "value", "desc", "note", "text",
                   "amount", "fee", "count", "seq", "number", "kind", "level", "class"}


def score_pair(source: dict, target: dict) -> tuple[float, str]:
    """源字段 → 目标字段 的相似度打分（0~1）与理由。纯规则 + 字符串相似度。"""
    sname = str(source.get("name") or "")
    tcode = str(target.get("code") or "")
    tname = str(target.get("name") or "")
    a = _norm(sname)
    if not a:
        return 0.0, ""
    if a == _norm(tcode):
        return 1.0, "字段名相同"
    if tname and a == _norm(tname):
        return 0.98, "字段名 = 中文名"
    best, reason = 0.0, ""
    for cand, label in ((tcode, "字段名"), (tname, "中文名")):
        c = _norm(cand)
        if not c:
            continue
        if a == c:
            sc, r = 1.0, f"{label}相同"
        elif c in a or a in c:
            sc, r = 0.85, f"{label}包含关系"
        else:
            sc, r = difflib.SequenceMatcher(None, a, c).ratio() * 0.8, f"{label}相似度"
        st, ct = set(_tokens(sname)), set(_tokens(cand))
        if st and ct:
            inter = st & ct
            # 只认「有信息量」的 token 重合：code / name / time / id 这类后缀太泛，
            # 否则 organiz_code 会和 dept_code 撞 0.8 分（都被误配）。
            if inter and (inter - _GENERIC_TOKENS):
                # 用 Jaccard：dept_name vs dept_code 只共享 dept → 1/3，不能算匹配
                ratio = len(inter) / max(1, len(st | ct))
                if ratio >= 0.5 and 0.7 + 0.15 * ratio > sc:
                    sc, r = 0.7 + 0.15 * ratio, "字段名 token 重合"
        if sc > best:
            best, reason = sc, r
    if best > 0:
        fs, ft = _family(source.get("type")), _family(target.get("map_type") or target.get("type"))
        if fs and ft:
            best += 0.05 if fs == ft else -0.1
            if fs != ft:
                reason += "（类型不一致）"
    return round(max(0.0, min(1.0, best)), 3), reason


def auto_match(source_fields: list[dict], target_fields: list[dict],
               top_k: int = 3, min_score: float = 0.45) -> dict:
    """给每个目标字段挑 top_k 个候选源字段（按分数降序）；未找到的 candidates 为空。"""
    items = []
    for t in target_fields:
        cands = []
        for s in source_fields:
            sc, reason = score_pair(s, t)
            if sc >= min_score:
                cands.append({"source": str(s.get("name") or ""), "score": sc, "reason": reason})
        cands.sort(key=lambda c: (-c["score"], c["source"]))
        items.append({"target": str(t.get("code") or ""), "candidates": cands[:max(1, int(top_k))]})
    return {"items": items}
