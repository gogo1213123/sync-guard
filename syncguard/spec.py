r"""数据采集目录（DOCX）解析 → 结构化 spec → 建仓 DDL / 链路骨架。

为什么要有这个模块
------------------
广东省《智慧健康核心数据集采集目录》与《全民健康数据采集目录》各是一份 DOCX：
一张表 = 一个数据集，字段、类型、长度、必填、主键全在表格里。手工誊抄 500+ 字段
既慢又容易错，所以这里把「文档 → spec → DDL」做成可复现的一条链：

    DOCX ──parse_docx──> Catalog(Dataset, Field) ──to_ddl──> CREATE TABLE (pg/mysql)
                                                 └─lineages──> 溯源链路骨架

只依赖标准库（zipfile + ElementTree），不引入 python-docx。

两种版式（自动识别）
--------------------
核心数据集 V1.3：

    标题  3.1. 门急诊诊疗信息
    表名  表名：ods_outpatient_info
    表头  序号|数据项名称|数据项代码|数据类型|长度|是否必填|主键|说明|值域定义

全民健康采集目录：

    标题  门急诊就诊记录（t_outpat_diag_record）
    表头  字段名|数据项|类型|宽度|要求|说明|来源

标题不能取「表格前最后一段」——两份文档在标题和表格之间都夹着
业务说明 / 建议提供数据表 / 建议提供模块 / 表名 若干段，直接取最后一段会得到
"建议提供模块：门诊医生工作站" 这种假标题（v0.8.0 初版就是这么错的，
把 15 张表合并成了 10 张）。所以这里改为按优先级在最近若干段里回找。
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _q(tag: str) -> str:
    return f"{{{W}}}{tag}"


# ------------------------------------------------------------------ 数据结构
@dataclass
class Field:
    name: str            # 中文名
    code: str            # 列名（文档里的英文代码）
    raw_type: str        # 文档原始类型（字符型 / S1 / DT ...）
    raw_len: str         # 文档原始长度（18 / AN..64 / 12,2 / 文本 ...）
    required: bool
    pk: bool = False
    note: str = ""
    values: str = ""     # 值域定义（核心数据集有，全民目录无）

    @property
    def is_text(self) -> bool:
        return self.raw_len.strip() in ("", "文本")


@dataclass
class Dataset:
    title: str
    section: str = ""             # 3.2.1
    table: str = ""               # 物理表名（不含 schema/前缀）
    doc_table: str = ""           # 文档自带表名 t_xxx
    fields: list[Field] = field(default_factory=list)
    layout: str = "hexin"         # hexin / quanmin

    @property
    def pk_fields(self) -> list[Field]:
        return [f for f in self.fields if f.pk]

    @property
    def entity_key(self) -> list[str]:
        """业务实体标识列：去掉机构、患者、业务编号之后剩下的那一段。"""
        keys = [f.code for f in self.pk_fields]
        drop = {"organiz_code", "org_code", "patient_id", "patient_org_no", "business_no"}
        return [k for k in keys if k not in drop]


@dataclass
class Catalog:
    source: str
    datasets: list[Dataset] = field(default_factory=list)

    def by_table(self) -> dict[str, Dataset]:
        return {d.table: d for d in self.datasets if d.table}


# ------------------------------------------------------------------ DOCX 读取
def _para_text(p) -> str:
    out = []
    for node in p.iter():
        if node.tag == _q("t"):
            out.append(node.text or "")
        elif node.tag == _q("tab"):
            out.append("\t")
        elif node.tag == _q("br"):
            out.append("\n")
    return "".join(out).strip()


def _blocks(path: str):
    """按文档顺序产出 ('p', 文本) / ('tbl', 行列表)。"""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(_q("body"))
    if body is None:
        return
    for child in body:
        if child.tag == _q("p"):
            t = _para_text(child)
            if t:
                yield "p", t
        elif child.tag == _q("tbl"):
            rows = []
            for tr in child.findall(_q("tr")):
                cells = []
                for tc in tr.findall(_q("tc")):
                    cells.append(" ".join(_para_text(p) for p in tc.iter(_q("p"))).strip())
                rows.append(cells)
            yield "tbl", rows


# ------------------------------------------------------------------ 版式识别
_RE_SECTION = re.compile(r"^(\d+(?:\.\d+)*)\.?\s*([\u4e00-\u9fa5（(].*)$")
_RE_DOC_TABLE = re.compile(r"[（(]\s*(t_[A-Za-z0-9_]+)\s*[)）]")
_RE_TABLE_LINE = re.compile(r"^表\s*名\s*[:：]\s*([A-Za-z][A-Za-z0-9_]*)")
_RE_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
# 目录（TOC）行：带点引导符或末尾是页码，如 "3.1.\t门急诊诊疗信息\t2"
_RE_TOC = re.compile(r"^\d+(?:\.\d+)*\.?\s*[\u4e00-\u9fa5（(].*\t\d+$")
_NOISE = re.compile(r"^(业务说明|建议提供|表\s*名|注\s*[:：]|说明\s*[:：]|字段说明|[（(]\s*\d+\s*[)）]|必填项|采集的数据|可参照|口径)")

# 核心数据集 → 默认物理表名（仅在文档既无「表名：」也无 (t_xxx) 时兜底）
DEFAULT_TABLE_MAP = {
    "门急诊诊疗信息": "outp_visit",
    "门急诊病历信息": "outp_medical_record",
    "门急诊诊断信息列表": "outp_diagnosis",
    "门急诊非药品医嘱记录": "outp_order_non_drug",
    "门急诊药品医嘱记录": "outp_order_drug",
    "门急诊手术及操作记录": "outp_operation",
    "门急诊诊疗费用记录": "outp_charge",
    "门急诊诊疗费用明细记录": "outp_charge_detail",
    "住院患者入院信息": "inp_admission",
    "住院患者诊断信息列表": "inp_diagnosis",
    "住院患者非药品医嘱记录": "inp_order_non_drug",
    "住院患者药品医嘱记录": "inp_order_drug",
    "住院患者手术/操作记录": "inp_operation",
    "住院患者诊疗费用记录": "inp_charge",
    "住院患者诊疗费用明细记录": "inp_charge_detail",
    "患者出院记录（小结）/死亡记录": "inp_discharge",
    "患者出院诊断信息列表": "inp_discharge_diagnosis",
    "医疗服务能力与医院质量安全指标": "kpi_medical_service",
    "资源配置与运行指标": "kpi_resource",
    "重点专业质量控制指标": "kpi_specialty",
}


def _cell(row: list[str], idx: int | None) -> str:
    if idx is None or idx >= len(row):
        return ""
    return row[idx]


def _find_col(header: list[str], *cands: str) -> int | None:
    for c in cands:
        for i, h in enumerate(header):
            if c in h.replace(" ", ""):
                return i
    return None


def _parse_hexin_table(rows: list[list[str]]) -> list[Field]:
    header = [h.replace(" ", "") for h in rows[0]]
    c_name = _find_col(header, "数据项名称", "名称")
    c_code = _find_col(header, "数据项代码", "代码")
    c_type = _find_col(header, "数据类型", "类型")
    c_len = _find_col(header, "长度")
    c_req = _find_col(header, "是否必填", "必填")
    c_pk = _find_col(header, "主键")
    c_note = _find_col(header, "说明")
    c_val = _find_col(header, "值域")
    out = []
    for r in rows[1:]:
        code = _cell(r, c_code).strip()
        if not _RE_CODE.match(code):
            continue
        out.append(Field(
            name=_cell(r, c_name).strip().lstrip("*"),
            code=code,
            raw_type=_cell(r, c_type).strip(),
            raw_len=_cell(r, c_len).strip(),
            required=_cell(r, c_req).strip() == "是",
            pk=_cell(r, c_pk).strip().upper() == "Y",
            note=_cell(r, c_note).strip(),
            values=_cell(r, c_val).strip(),
        ))
    return out


def _parse_quanmin_table(rows: list[list[str]]) -> list[Field]:
    header = [h.replace(" ", "") for h in rows[0]]
    c_code = _find_col(header, "字段名")
    c_name = _find_col(header, "数据项")
    c_type = _find_col(header, "类型")
    c_len = _find_col(header, "宽度")
    c_req = _find_col(header, "要求")
    c_note = _find_col(header, "说明")
    out = []
    for r in rows[1:]:
        code = _cell(r, c_code).strip()
        if not _RE_CODE.match(code):
            continue
        note = _cell(r, c_note)
        out.append(Field(
            name=_cell(r, c_name).strip(),
            code=code,
            raw_type=_cell(r, c_type).strip(),
            raw_len=_cell(r, c_len).strip(),
            required=_cell(r, c_req).strip() == "必填",
            pk="主键" in note,          # 全民目录用「联合主键：…」写在说明里
            note=note,
        ))
    return out


def _layout_of(rows: list[list[str]]) -> str | None:
    if not rows:
        return None
    head = [h.replace(" ", "") for h in rows[0]]
    if "字段名" in head and "宽度" in head:
        return "quanmin"
    if any("数据项" in h for h in head) and "主键" in head:
        return "hexin"
    return None


def _pick_title(recent: list[str]) -> str:
    """在表格前最近若干段里按优先级挑标题（见模块 docstring 的踩坑说明）。"""
    for t in reversed(recent):                       # 1. 带编号的小节标题
        if _RE_SECTION.match(t):
            return t
    for t in reversed(recent):                       # 2. 自带 (t_xxx) 的标题
        if _RE_DOC_TABLE.search(t):
            return t
    for t in reversed(recent):                       # 3. 像标题的短段（不以句号结尾）
        if not _NOISE.match(t) and len(t) <= 30 and not t.rstrip().endswith(("。", "：", ":")):
            return t
    for t in reversed(recent):                       # 4. 兜底：最后一段非噪声
        if not _NOISE.match(t):
            return t
    return ""


def _pick_table(recent: list[str]) -> str:
    """文档里显式的物理表名：『表名：ods_xxx』 优先，其次 (t_xxx)。"""
    for t in reversed(recent):
        m = _RE_TABLE_LINE.match(t.strip())
        if m:
            return m.group(1)
    for t in reversed(recent):
        m = _RE_DOC_TABLE.search(t)
        if m:
            return m.group(1)
    return ""


def _dump_blocks(path: str):
    """读取 Word 文档的文本导出（[[TABLE n rows=m]] + "| a | b |" 行），产出与 _blocks 相同的块序列。"""
    rows: list[list[str]] | None = None
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            s = raw.strip()
            if s.startswith("[[TABLE ") and s.endswith("]]"):
                if rows:
                    yield "tbl", rows
                rows = []
                continue
            if rows is not None:
                if s.startswith("|") and s.endswith("|"):
                    rows.append([c.strip() for c in s[1:-1].split("|")])
                    continue
                yield "tbl", rows
                rows = None
            if s and not _RE_TOC.match(s):
                yield "p", s
    if rows:
        yield "tbl", rows


def parse_dump(path: str, name_map: dict[str, str] | None = None) -> Catalog:
    """解析 Word 文档的文本导出（.txt dump）——与 parse_docx 共用版式识别与标题回找。"""
    return _parse_blocks(_dump_blocks(path), path, name_map)


def parse_docx(path: str, name_map: dict[str, str] | None = None) -> Catalog:
    """解析采集目录 DOCX。版式自动识别，标题在表格前若干段里按优先级回找。"""
    return _parse_blocks(_blocks(path), path, name_map)


def _parse_blocks(blocks, source: str, name_map: dict[str, str] | None = None) -> Catalog:
    name_map = {**DEFAULT_TABLE_MAP, **(name_map or {})}
    cat = Catalog(source=source)
    recent: list[str] = []
    for kind, val in blocks:
        if kind == "p":
            recent.append(val)
            if len(recent) > 12:
                recent.pop(0)
            continue
        rows: list[list[str]] = val
        layout = _layout_of(rows)
        if not layout:
            continue
        title = _pick_title(recent)
        doc_table = _pick_table(recent)
        fields = (_parse_hexin_table if layout == "hexin" else _parse_quanmin_table)(rows)
        recent = []
        if not fields:
            continue
        m_sec = _RE_SECTION.match(title)
        section = m_sec.group(1) if m_sec else ""
        title = m_sec.group(2).strip() if m_sec else title
        title = _RE_DOC_TABLE.sub("", title).strip()
        base = doc_table or name_map.get(title, "")
        if not base:
            base = re.sub(r"\W+", "_", title).strip("_").lower() or "unnamed"
        if not title:                                  # KPI 类小节没有标题，用表名兜底
            title = next((k for k, v in name_map.items() if v == base), base)
        cat.datasets.append(Dataset(title=title, section=section, table=base,
                                    doc_table=doc_table, fields=fields, layout=layout))
    return cat

# ------------------------------------------------------------------ 类型映射
_TYPES = {
    "pg":    {"char": "varchar({n})", "text": "text", "num": "numeric({p},{s})", "num0": "numeric({p})",
              "dt": "timestamp", "d": "date", "q": '"'},
    "mysql": {"char": "varchar({n})", "text": "text", "num": "decimal({p},{s})", "num0": "decimal({p})",
              "dt": "datetime", "d": "date", "q": "`"},

}
_CHAR_LIMIT = {"pg": 4000, "mysql": 2000}


def _num_len(raw: str) -> tuple[int, int] | None:
    """解析 '12,2' / '12，2' / 'N..10,2' / 'N3..5,2' / 'N1' / 'N..4' → (p, s)。"""
    s = raw.replace("，", ",")
    nums = re.findall(r"\d+", s)
    if not nums:
        return None
    if "," in s and len(nums) >= 2:
        return int(nums[-2]), int(nums[-1])   # "N3..5,2" -> (5,2)，"12,2" -> (12,2)
    return int(nums[-1]), 0


def _char_len(raw: str) -> int:
    """解析 '18' / 'AN..64' / 'AN1' / 'AN..2000' → 字符数；无法判断返回 0（= 不定长）。"""
    s = raw.strip().upper()
    if not s:
        return 0
    m = re.search(r"(\d+)", s)
    return int(m.group(1)) if m else 0


def sql_type(f: Field, dialect: str) -> str:
    t = _TYPES[dialect]
    raw_t = f.raw_type.strip()
    raw_l = f.raw_len.strip().upper()

    if raw_t in ("日期",) or (raw_t == "D") or (not raw_t and raw_l.startswith("D")):
        return t["d"]
    if raw_t in ("时间", "DT"):
        return t["dt"]
    if raw_t in ("数值", "数值型", "N"):
        p, s = _num_len(f.raw_len) or (18, 0)
        return t["num"].format(p=p, s=s) if s else t["num0"].format(p=p)
    n = _char_len(f.raw_len)
    if f.is_text or n == 0:
        return t["text"]
    limit = _CHAR_LIMIT[dialect]
    if limit and n > limit:
        return t["text"]
    return t["char"].format(n=n)


def _qi(name: str, dialect: str) -> str:
    q = _TYPES[dialect]["q"]
    return f"{q}{name}{q}"


def _lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def dataset_ddl(ds: Dataset, dialect: str = "pg", schema: str = "", prefix: str = "ods_") -> str:
    """生成单表 CREATE TABLE（含主键与注释）。"""
    if dialect not in _TYPES:
        raise ValueError(f"不支持的方言：{dialect}（pg/mysql）")
    table = ds.table if (not prefix or ds.table.startswith(prefix)) else f"{prefix}{ds.table}"
    full = f"{schema}.{table}" if schema else table
    lines = [f"-- {ds.title}" + (f"（{ds.section}）" if ds.section else "")]
    cols = []
    for f in ds.fields:
        null = " NOT NULL" if (f.required or f.pk) else ""
        cmt = ""
        if dialect == "mysql":
            cmt = " COMMENT " + _lit(f"{f.name}｜{f.raw_type}{f.raw_len}")
        cols.append(f"    {_qi(f.code, dialect)} {sql_type(f, dialect)}{null}{cmt}".rstrip())
    pk = [f.code for f in ds.pk_fields]
    if pk:
        cols.append("    PRIMARY KEY (" + ", ".join(_qi(c, dialect) for c in pk) + ")")
    lines.append(f"CREATE TABLE IF NOT EXISTS {full} (")
    lines.append(",\n".join(cols))
    lines.append(");")
    if dialect == "pg":
        lines.append(f"COMMENT ON TABLE {full} IS {_lit(ds.title)};")
        for f in ds.fields:
            label = f"{f.name}（{f.raw_type}{f.raw_len}）" + (f" 说明：{f.note}" if f.note else "")
            lines.append(f"COMMENT ON COLUMN {full}.{_qi(f.code, dialect)} IS {_lit(label)};")
    return "\n".join(lines)


def render_ddl(cat: Catalog, dialect: str = "pg", schema: str = "", prefix: str = "ods_") -> str:
    out = [f"-- source: {cat.source}", f"-- datasets: {len(cat.datasets)}", ""]
    for ds in cat.datasets:
        out.append(dataset_ddl(ds, dialect, schema, prefix))
        out.append("")
    return "\n".join(out)


# ------------------------------------------------------------------ 链路骨架
_ID_COLS = ("organiz_code", "org_code", "adm_no", "inpatient_no", "patient_id",
            "patient_org_no", "diag_no", "hospital_no")


def _section_key(ds: Dataset) -> list[int]:
    return [int(p) for p in ds.section.split(".")] if ds.section else [999]


def lineages(cat: Catalog, conn: str = "TODO_conn", schema: str = "ods",
             prefix: str = "ods_") -> list[dict]:
    """按「实体域」把数据集串成溯源链。

    规则：主键含 adm_no/diag_no → 门急诊域；含 inpatient_no/hospital_no → 住院域。
    每跳的 key_cols 取该表主键里的标识列（机构 + 实体号 + 患者）。
    """
    domains: dict[str, list[Dataset]] = {}
    solo: list[Dataset] = []
    for ds in cat.datasets:
        codes = {f.code for f in ds.pk_fields}
        if codes & {"adm_no", "diag_no"}:
            domains.setdefault("outpatient", []).append(ds)
        elif codes & {"inpatient_no", "hospital_no"}:
            domains.setdefault("inpatient", []).append(ds)
        else:
            solo.append(ds)
    out = []
    for name, dss in sorted(domains.items()):
        dss = sorted(dss, key=_section_key)
        hops = [{"conn": conn, "schema": schema, "table": f"{prefix}{ds.table}",
                 "title": ds.title,
                 "key_cols": [f.code for f in ds.pk_fields if f.code in _ID_COLS]}
                for ds in dss]
        out.append({"name": name, "hops": hops})
    for ds in solo:
        out.append({"name": ds.table, "hops": [{
            "conn": conn, "schema": schema, "table": f"{prefix}{ds.table}",
            "title": ds.title,
            "key_cols": [f.code for f in ds.pk_fields]}]})
    return out
