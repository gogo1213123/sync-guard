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

import csv
import difflib
import io
import json
import os
import re
import time
import zipfile
from xml.etree import ElementTree as ET

from syncguard import spec as sp
from syncguard import workspace
from syncguard.connstore import home_dir

SOURCE_NAMES = {
    "hexin": "广东省智慧健康核心数据集 V1.3",
    "quanmin": "广东省全民健康数据采集目录",
}


def catalog_path(owner: str | None = None) -> str:
    """标准表目录 JSON。v4.0.0：传 owner 就是该账号工作区里的（users/<账号>/std_tables.json）。"""
    if owner:
        return os.path.join(workspace.user_root(owner), "std_tables.json")
    return os.path.join(home_dir(), "std_tables.json")


def rule_tables_dir(owner: str | None = None) -> str:
    """规则表文件夹：每个导入的规则表都归一成一份 CSV 存这里（可直接用 Excel 打开 / 重新导入 / 删掉即失效）。

    位置：v4.0.0 起按账号放 ``SYNCGUARD_HOME/users/<账号>/rule_tables/``（owner 为空时退回旧的
    ``SYNCGUARD_HOME/rule_tables/``）。和 ``std_tables.json``（索引）分开放：
    JSON 是给程序读的合并目录，文件夹里是「一份文件 = 一次导入」的可管理原件（统一格式）。
    """
    if owner:
        return os.path.join(workspace.user_root(owner), "rule_tables")
    return os.path.join(home_dir(), "rule_tables")


_NORM_HEADER = ["表名", "中文表名", "字段名", "数据项", "类型", "长度", "必填", "主键", "说明", "值域"]


def _rule_file_name(original: str) -> str:
    """原文件名 → 归一化 CSV 文件名（保留中文，去掉路径与非法字符）。"""
    stem = os.path.splitext(os.path.basename(str(original or "")))[0].strip()
    stem = re.sub(r'[\\/:*?"<>|\s]+', "_", stem).strip("._") or "rule_table"
    return f"{stem}.csv"


def _tables_to_csv(tables: list[dict]) -> bytes:
    """统一格式：一张表一个字段一行（列和 CSV 导入认的列一致 → 这份 CSV 可以再直接导入）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(_NORM_HEADER)
    for t in tables:
        for f in t.get("fields") or []:
            w.writerow([
                t.get("table", ""), t.get("title", ""), f.get("code", ""), f.get("name", ""),
                f.get("raw_type", ""), f.get("raw_len", ""),
                "是" if f.get("required") else "", "Y" if f.get("pk") else "",
                f.get("note", ""), f.get("values", ""),
            ])
    return buf.getvalue().encode("utf-8-sig")   # 带 BOM：Windows 上 Excel 直接打开不乱码


def _store_rule_file(original_name: str, tables: list[dict], owner: str | None = None) -> str:
    """把这次导入的表写成一份归一化 CSV（rule_tables/<名字>.csv），并给每张表记上 file。"""
    if not tables:
        return ""
    fn = _rule_file_name(original_name)
    d = rule_tables_dir(owner)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fn), "wb") as f:
        f.write(_tables_to_csv(tables))
    for t in tables:
        t["file"] = fn
    return fn


def load_catalog(owner: str | None = None) -> dict:
    p = catalog_path(owner)
    if not os.path.exists(p):
        return {"imported_at": "", "sources": [], "tables": []}
    with open(p, "r", encoding="utf-8") as f:
        doc = json.load(f) or {}
    doc.setdefault("imported_at", "")
    doc.setdefault("sources", [])
    doc.setdefault("tables", [])
    # 规则表文件夹里的文件被手动删掉（或整个文件夹清了）→ 对应标准表自动失效，不用两头维护
    d = rule_tables_dir(owner)
    if os.path.isdir(d):
        alive = {fn for fn in os.listdir(d) if fn.lower().endswith(".csv")}
        doc["tables"] = [t for t in doc["tables"] if not t.get("file") or t.get("file") in alive]
        doc["sources"] = [s for s in doc["sources"] if not s.get("rule_file") or s.get("rule_file") in alive]
    return doc


def list_rule_files(owner: str | None = None) -> list[dict]:
    """规则表文件夹里已经归一化好的文件清单（管理/删除用）。"""
    d = rule_tables_dir(owner)
    if not os.path.isdir(d):
        return []
    doc = load_catalog(owner)
    src_by_rule = {s.get("rule_file"): s for s in doc.get("sources", []) if s.get("rule_file")}
    tables_by_file: dict[str, list] = {}
    for t in doc.get("tables", []):
        if t.get("file"):
            tables_by_file.setdefault(t["file"], []).append(t)
    out = []
    for fn in sorted(os.listdir(d)):
        if not fn.lower().endswith(".csv"):
            continue
        full = os.path.join(d, fn)
        try:
            stt = os.stat(full)
        except OSError:
            continue
        s = src_by_rule.get(fn) or {}
        tbs = tables_by_file.get(fn, [])
        out.append({
            "file": fn,
            "original": s.get("file") or "",
            "size": stt.st_size,
            "modified_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stt.st_mtime)),
            "tables": len(tbs),
            "fields": sum(len(t.get("fields") or []) for t in tbs),
        })
    return out


def delete_rule_file(name: str, owner: str | None = None) -> dict:
    """删掉 rule_tables/ 里的一个文件，并把它带来的标准表从目录里摘掉（幂等）。"""
    raw = str(name or "").strip()
    fn = os.path.basename(raw)
    if not fn or fn != raw or not fn.lower().endswith(".csv") or ".." in fn:
        raise ValueError("文件名不合法")
    full = os.path.join(rule_tables_dir(owner), fn)
    existed = os.path.exists(full)
    # 先读目录（文件还在 → 这次导入的表还看得到），再删文件、摘表、回写
    doc = load_catalog(owner)
    removed = [t.get("table") for t in doc.get("tables", []) if t.get("file") == fn]
    doc["tables"] = [t for t in doc.get("tables", []) if t.get("file") != fn]
    doc["sources"] = [s for s in doc.get("sources", []) if s.get("rule_file") != fn]
    if existed:
        os.remove(full)
    save_catalog(doc, owner=owner)
    return {"file": fn, "existed": existed, "removed_tables": removed}


def save_catalog(doc: dict, owner: str | None = None) -> None:
    p = catalog_path(owner)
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


def _dataset_to_table(ds) -> dict:
    """spec.Dataset → 标准表目录里的一张表。"""
    return {
        "table": ds.table,
        "title": ds.title,
        "section": ds.section,
        "doc_table": ds.doc_table,
        "kind": ds.layout,
        "source": SOURCE_NAMES.get(ds.layout, ds.layout),
        "pk": [f.code for f in ds.pk_fields],
        "fields": [_field_dict(f) for f in ds.fields],
    }


def import_files(paths: list[str], owner: str | None = None) -> dict:
    """解析若干 .docx / .txt 导出 → 覆盖写 std_tables.json（同时每个文件存一份归一化 CSV 到 rule_tables/）。"""
    tables: list[dict] = []
    seen: set[str] = set()
    sources: list[dict] = []
    for path in paths:
        if not os.path.exists(path):
            raise FileNotFoundError(f"文件不存在：{path}")
        cat = sp.parse_dump(path) if path.lower().endswith(".txt") else sp.parse_docx(path)
        kind = cat.datasets[0].layout if cat.datasets else ""
        base = os.path.basename(path)
        got = [_dataset_to_table(ds) for ds in cat.datasets if ds.table and ds.table not in seen]
        seen.update(t["table"] for t in got)
        rule_file = _store_rule_file(base, got, owner)
        tables.extend(got)
        sources.append({
            "file": base,
            "rule_file": rule_file,
            "kind": kind,
            "name": SOURCE_NAMES.get(kind, kind or "未知版式"),
            "tables": len(got),
            "fields": sum(len(t.get("fields") or []) for t in got),
        })
    doc = {
        "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sources": sources,
        "tables": tables,
    }
    save_catalog(doc, owner=owner)
    return doc


# ------------------------------------------------------------------ 网页上传导入
_ABC = "是y yes1true必填pkx"
_MISSING = {"", "-", "—", "无", "none", "null", "n/a"}


def _truthy(v) -> bool:
    s = str(v or "").strip().lower()
    return s in ("是", "y", "yes", "1", "true", "必填", "pk", "√", "✓", "x")


def _cell(row: list, idx) -> str:
    if idx is None or idx >= len(row):
        return ""
    return str(row[idx] or "").strip()


def _find_col(header: list[str], *cands: str):
    for c in cands:
        for i, h in enumerate(header):
            if c and c.lower() in str(h).lower():
                return i
    return None


def _rows_to_dataset(rows: list[list[str]], default_table: str, default_title: str = "") -> dict | None:
    """CSV / XLSX 规则表：一行一个字段，按表头同义词找列 → 一张（或多张）标准表。

    支持的列（缺了能认的都行）：表名 / 中文表名 / 字段名（或 字段代码、数据项代码）/ 数据项（中文名）/
    类型 / 长度 / 必填 / 主键 / 说明 / 值域。没有「表名」列时用文件名当表名。
    """
    header_idx = None
    cols: dict = {}
    for i, row in enumerate(rows):
        hdr = [str(c or "").strip() for c in row]
        code_i = _find_col(hdr, "字段代码", "字段名", "数据项代码", "英文名", "column", "field", "code")
        if code_i is None:
            continue
        header_idx = i
        cols = {
            "code": code_i,
            "name": _find_col(hdr, "数据项", "中文名", "中文名称", "数据项名称", "name"),
            "table": _find_col(hdr, "表名", "目标表", "table"),
            "title": _find_col(hdr, "中文表名", "数据集", "title"),
            "type": _find_col(hdr, "数据类型", "文档类型", "类型", "type"),
            "len": _find_col(hdr, "长度", "宽度", "len", "width"),
            "required": _find_col(hdr, "是否必填", "必填", "要求", "required"),
            "pk": _find_col(hdr, "联合主键", "主键", "pk"),
            "note": _find_col(hdr, "说明", "备注", "描述", "note", "desc"),
            "values": _find_col(hdr, "值域", "values"),
        }
        break
    if header_idx is None:
        return None

    grouped: dict[str, list] = {}
    titles: dict[str, str] = {}
    for row in rows[header_idx + 1:]:
        code = _cell(row, cols["code"])
        if not code or code.lower() in _MISSING:
            continue
        tname = _cell(row, cols["table"]) or default_table
        tname = re.sub(r"[^A-Za-z0-9_]+", "_", tname).strip("_") or default_table
        if cols["title"] is not None and _cell(row, cols["title"]):
            titles.setdefault(tname, _cell(row, cols["title"]))
        f = sp.Field(
            name=_cell(row, cols["name"]) or code,
            code=code,
            raw_type=_cell(row, cols["type"]),
            raw_len=_cell(row, cols["len"]),
            required=_truthy(_cell(row, cols["required"])),
            pk=_truthy(_cell(row, cols["pk"])),
            note=_cell(row, cols["note"]),
            values=_cell(row, cols["values"]),
        )
        grouped.setdefault(tname, []).append(f)

    out = None
    for tname, fields in grouped.items():
        if not fields:
            continue
        ds = sp.Dataset(title=titles.get(tname) or default_title or tname, table=tname,
                        fields=fields, layout="upload")
        out = out or []
        out.append(_dataset_to_table(ds))
    return out


_XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _xlsx_sheets(data: bytes) -> list[list[list[str]]]:
    """极简 xlsx 读取（标准库 zipfile + ElementTree，只用第一个 sheet 也可）。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{_XL}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_XL}t")))
        names = sorted(n for n in z.namelist()
                       if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        sheets = []
        for n in names:
            root = ET.fromstring(z.read(n))
            rows = []
            for row in root.iter(f"{_XL}row"):
                vals = []
                for c in row.findall(f"{_XL}c"):
                    typ = c.get("t")
                    v = c.find(f"{_XL}v")
                    if typ == "s" and v is not None:
                        idx = int(v.text or "0")
                        vals.append(shared[idx] if idx < len(shared) else "")
                    elif typ == "inlineStr":
                        vals.append("".join(x.text or "" for x in c.iter(f"{_XL}t")))
                    else:
                        vals.append((v.text or "") if v is not None else "")
                rows.append(vals)
            if rows:
                sheets.append(rows)
        return sheets


def _table_name_from_file(filename: str) -> str:
    stem = os.path.splitext(os.path.basename(filename))[0]
    return re.sub(r"[^A-Za-z0-9_]+", "_", stem).strip("_") or "rule_table"


def _docx_or_dump_bytes(filename: str, data: bytes, owner: str | None = None):
    """docx / txt 文本导出：写到账号工作区 tmp（或旧 SYNCGUARD_HOME/tmp）下再交给 spec 解析（不碰 C 盘）。"""
    suffix = os.path.splitext(filename)[1].lower() or ".docx"
    tmpdir = workspace.user_path(owner, "tmp") if owner else os.path.join(home_dir(), "tmp")
    os.makedirs(tmpdir, exist_ok=True)
    tmp = os.path.join(tmpdir, f"std_upload_{int(time.time() * 1000)}{suffix}")
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        cat = sp.parse_dump(tmp) if suffix == ".txt" else sp.parse_docx(tmp)
        return [_dataset_to_table(ds) for ds in cat.datasets]
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


ZIP_MAX_UNCOMPRESSED = 200 * 1024 * 1024   # 解压后上限（v2.0.1）

def _check_zip_budget(data: bytes, suffix: str) -> None:
    """docx / xlsx 本质是 zip：先看解压后总量，挡 zip 炸弹与「几 KB 包解开几百 MB」。"""
    if suffix not in (".docx", ".xlsx"):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            total = sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile as e:
        raise ValueError(f"文件不是有效的 {suffix}（压缩包损坏）：{e}") from e
    if total > ZIP_MAX_UNCOMPRESSED:
        raise ValueError(
            f"解压后体积过大（{total // (1024 * 1024)} MB，上限 "
            f"{ZIP_MAX_UNCOMPRESSED // (1024 * 1024)} MB），已拒绝"
        )

def import_bytes(filename: str, data: bytes, owner: str | None = None) -> dict:
    """网页上传：按后缀解析（.docx / .xlsx / .csv / .txt 文本导出）→ 并入标准表目录。"""
    name = os.path.basename(filename or "")
    suffix = os.path.splitext(name)[1].lower()
    _check_zip_budget(data, suffix)
    if suffix not in (".docx", ".xlsx", ".csv", ".txt"):
        raise ValueError(f"不支持的文件类型：{suffix or '(无后缀)'}（支持 .docx / .xlsx / .csv / .txt）")
    if not data:
        raise ValueError("文件是空的")
    default_table = _table_name_from_file(name)

    if suffix == ".docx":
        tables = _docx_or_dump_bytes(name, data, owner)
    elif suffix == ".txt":
        tables = _docx_or_dump_bytes(name, data, owner)
    elif suffix == ".csv":
        text = None
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("CSV 编码认不出来（试试另存为 UTF-8）")
        rows = [r for r in csv.reader(io.StringIO(text)) if any(str(c or "").strip() for c in r)]
        tables = _rows_to_dataset(rows, default_table) or []
    else:  # .xlsx
        sheets = _xlsx_sheets(data)
        tables = []
        for rows in sheets:
            got = _rows_to_dataset(rows, default_table)
            if got:
                tables.extend(got)

    if not tables:
        raise ValueError("没识别到字段表格：需要表头包含「字段名 / 字段代码 / 数据项代码」之类的列"
                         "（.docx 需要是采集目录版式：数据项代码+主键 或 字段名+宽度）")

    # 统一格式落盘：rule_tables/<原文件名>.csv（以后可直接再导入 / 用 Excel 打开 / 删掉即失效）
    rule_file = _store_rule_file(name, tables, owner)

    doc = load_catalog(owner)
    new_names = {t["table"] for t in tables}
    keep = [t for t in doc.get("tables", [])
            if t.get("file") != rule_file and t.get("table") not in new_names]
    for t in tables:
        t["source"] = t.get("source") or f"上传：{name}"
        keep.append(t)
    doc["tables"] = keep
    doc["imported_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    srcs = [s for s in doc.get("sources", [])
            if s.get("rule_file") != rule_file and s.get("file") != name]
    srcs.append({
        "file": name, "rule_file": rule_file, "kind": "upload", "name": f"上传：{name}",
        "tables": len(tables), "fields": sum(len(t.get("fields") or []) for t in tables),
    })
    doc["sources"] = srcs
    save_catalog(doc, owner=owner)
    return {
        "imported": [{"table": t["table"], "title": t.get("title", ""),
                      "field_count": len(t.get("fields") or [])} for t in tables],
        "rule_file": rule_file,
        "tables": len(doc["tables"]),
    }


def summarize(doc: dict | None = None, owner: str | None = None) -> dict:
    """列表用摘要（不带 fields 明细）；files = rule_tables/ 里的文件清单（管理/删除用）。"""
    doc = doc or load_catalog(owner)
    return {
        "imported_at": doc.get("imported_at", ""),
        "sources": doc.get("sources", []),
        "files": list_rule_files(owner),
        "dir": rule_tables_dir(owner),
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


def get_table(name: str, owner: str | None = None) -> dict | None:
    name = (name or "").strip()
    if not name:
        return None
    for t in load_catalog(owner).get("tables", []):
        if t.get("table") == name:
            return t
    for t in load_catalog(owner).get("tables", []):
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
