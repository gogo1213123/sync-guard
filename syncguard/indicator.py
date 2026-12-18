"""指标开发：规则表（xlsx）→ 模块清单 → 三件套 → 装载 → 校验。

对应专病指标开发的简化版流程：

    规则表（一个 sheet = 一个病种；一行 = 一个指标字段）
      → 模块（表单）清单
      → 三件套：探查 SQL / 提取 SQL / 方案 md
      → 装载进 crf_<表单> 目标表
      → 校验：逐字段非空率 / 主键重复 / 源目标行数对账

规则表只支持「匹配字段 = 某值 → 取某列」的**透视**模式，不执行任意 SQL 表达式。
xlsx 用标准库 zipfile + ElementTree 读（不引 openpyxl），与 spec.py 的 DOCX 解析同套路。
"""
from __future__ import annotations

import json
import os
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

import yaml

from syncguard import control
from syncguard.config import _resolve_dsn
from syncguard.db import Db

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

# 规则表列名（演示版契约）
COLUMNS = ["表单", "目标表", "字段编码", "字段名称", "字段类型",
           "匹配字段", "匹配值", "取值列", "是否开发", "备注"]
REQUIRED = ["表单", "目标表", "字段编码", "字段名称", "字段类型",
            "匹配字段", "匹配值", "取值列"]

ENTITY_ALIAS = "vid"
TIME_ALIAS = "jcsj"


class IndicatorError(RuntimeError):
    pass


# ------------------------------------------------------------------ 数据模型
@dataclass
class RuleField:
    form: str
    target_table: str
    code: str
    name: str
    dtype: str
    match_field: str
    match_value: str
    value_col: str
    enabled: bool
    note: str
    row_no: int


@dataclass
class RuleModule:
    form: str
    target_table: str
    fields: list[RuleField] = field(default_factory=list)

    @property
    def enabled_fields(self) -> list[RuleField]:
        return [f for f in self.fields if f.enabled]

    @property
    def skipped_fields(self) -> list[RuleField]:
        return [f for f in self.fields if not f.enabled]


@dataclass
class RuleBook:
    path: str
    sheet: str
    modules: list[RuleModule] = field(default_factory=list)

    def forms(self) -> list[str]:
        return [m.form for m in self.modules]

    def module(self, form: str) -> RuleModule:
        for m in self.modules:
            if m.form == form:
                return m
        raise IndicatorError(f"规则表里没有表单：{form}")


@dataclass
class IndicatorJob:
    path: str
    name: str
    description: str
    source_dsn: str
    source_table: str
    entity_column: str
    time_column: str
    target_dsn: str
    rules_file: str
    rules_sheet: str
    key: list[str]
    run_dir: str


# ------------------------------------------------------------------ xlsx 读取
def _col_index(ref: str) -> int:
    """'C12' -> 2（从 0 开始）"""
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return n - 1


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    try:
        data = z.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(data)
    out = []
    for si in root:
        out.append("".join(t.text or "" for t in si.iter(f"{{{NS}}}t")))
    return out


def _sheet_path(z: zipfile.ZipFile, sheet: str) -> str:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    rid = None
    for s in wb.iter(f"{{{NS}}}sheet"):
        if s.get("name") == sheet:
            rid = s.get(f"{{{RNS}}}id")
            break
    if not rid:
        raise IndicatorError(f"规则表里没有 sheet：{sheet}")
    for rel in rels:
        if rel.get("Id") == rid:
            t = (rel.get("Target") or "").lstrip("/")
            return t if t.startswith("xl/") else "xl/" + t
    raise IndicatorError(f"sheet {sheet} 找不到对应的工作表文件")


def _read_rows(path: str, sheet: str) -> list[tuple[int, list[str]]]:
    """读一个 sheet：返回 [(Excel 行号, [单元格文本...])]。"""
    if not os.path.exists(path):
        raise IndicatorError(f"规则表不存在：{path}")
    with zipfile.ZipFile(path) as z:
        shared = _shared_strings(z)
        xml = ET.fromstring(z.read(_sheet_path(z, sheet)))
    out = []
    for row in xml.iter(f"{{{NS}}}row"):
        rno = int(row.get("r") or 0)
        vals: dict[int, str] = {}
        for c in row.findall(f"{{{NS}}}c"):
            idx = _col_index(c.get("r") or "")
            t = c.get("t")
            if t == "s":
                v = c.find(f"{{{NS}}}v")
                text = shared[int(v.text)] if v is not None and v.text else ""
            elif t == "inlineStr":
                text = "".join(x.text or "" for x in c.iter(f"{{{NS}}}t"))
            else:
                v = c.find(f"{{{NS}}}v")
                text = (v.text or "") if v is not None else ""
            vals[idx] = text.strip()
        if vals:
            width = max(vals) + 1
            out.append((rno, [vals.get(i, "") for i in range(width)]))
    return out


# ------------------------------------------------------------------ 规则解析
def _truthy(v: str) -> bool:
    s = (v or "").strip().lower()
    if s in ("", "是", "y", "yes", "true", "1"):
        return True
    if s in ("否", "n", "no", "false", "0"):
        return False
    raise IndicatorError(f"「是否开发」只能是 是/否，拿到：{v!r}")


def parse_rules(path: str, sheet: str) -> RuleBook:
    rows = _read_rows(path, sheet)
    if not rows:
        raise IndicatorError(f"规则表 sheet「{sheet}」是空的")
    header_row_no, header = rows[0]
    idx = {h.strip(): i for i, h in enumerate(header) if h.strip()}
    missing = [c for c in REQUIRED if c not in idx]
    if missing:
        raise IndicatorError(
            f"规则表缺少列：{', '.join(missing)}（表头在第 {header_row_no} 行）")

    modules: dict[str, RuleModule] = {}

    def cell(cells: list[str], col: str) -> str:
        i = idx.get(col)
        return cells[i].strip() if (i is not None and i < len(cells)) else ""

    for rno, cells in rows[1:]:
        form = cell(cells, "表单")
        if not form:
            continue
        code = cell(cells, "字段编码")
        if not code:
            raise IndicatorError(f"规则表第 {rno} 行缺少字段编码")
        target = cell(cells, "目标表") or f"crf_{form}"
        mod = modules.get(form)
        if mod is None:
            mod = RuleModule(form=form, target_table=target)
            modules[form] = mod
        elif target != mod.target_table:
            raise IndicatorError(
                f"规则表第 {rno} 行目标表 {target} 与表单 {form} 的 {mod.target_table} 不一致")
        mod.fields.append(RuleField(
            form=form, target_table=mod.target_table, code=code,
            name=cell(cells, "字段名称") or code,
            dtype=cell(cells, "字段类型") or "text",
            match_field=cell(cells, "匹配字段") or "item_name",
            match_value=cell(cells, "匹配值"),
            value_col=cell(cells, "取值列") or "result_num",
            enabled=_truthy(cell(cells, "是否开发")),
            note=cell(cells, "备注"), row_no=rno))

    if not modules:
        raise IndicatorError(f"规则表 sheet「{sheet}」里没有可用的表单行")
    for m in modules.values():
        mf = {f.match_field for f in m.enabled_fields}
        if len(mf) > 1:
            raise IndicatorError(
                f"表单 {m.form} 的启用字段匹配字段不一致：{', '.join(sorted(mf))}")
        if not m.enabled_fields:
            raise IndicatorError(f"表单 {m.form} 没有启用字段（是否开发全是 否）")
    return RuleBook(path=os.path.abspath(path), sheet=sheet, modules=list(modules.values()))


# ------------------------------------------------------------------ 作业配置
def load_indicator_job(path: str) -> IndicatorJob:
    path = os.path.abspath(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise IndicatorError(f"找不到作业配置：{path}") from e
    if str(raw.get("kind") or "") != "indicator":
        raise IndicatorError(f"{os.path.basename(path)} 不是指标作业（需要 kind: indicator）")
    base = os.path.dirname(path)
    src = raw.get("source") or {}
    tgt = raw.get("target") or {}
    rules = raw.get("rules") or {}
    try:
        return IndicatorJob(
            path=path,
            name=str(raw["name"]),
            description=raw.get("description", ""),
            source_dsn=_resolve_dsn(src["dsn"], base),
            source_table=src["table"],
            entity_column=src.get("entity_column", "empi"),
            time_column=src.get("time_column", "report_time"),
            target_dsn=_resolve_dsn(tgt["dsn"], base),
            rules_file=os.path.normpath(os.path.join(base, rules["file"])),
            rules_sheet=rules["sheet"],
            key=list(raw.get("key") or [ENTITY_ALIAS, TIME_ALIAS]),
            run_dir=os.path.normpath(os.path.join(base, raw.get("run_dir", "runs"))),
        )
    except KeyError as e:
        raise IndicatorError(f"指标作业缺少配置：{e}") from e


# ------------------------------------------------------------------ 三件套生成
def _lit(s: str) -> str:
    return str(s).replace("'", "''")


def _match_field(module: RuleModule) -> str:
    return module.enabled_fields[0].match_field


def probe_sql(book: RuleBook, module: RuleModule, job: IndicatorJob) -> str:
    mf = _match_field(module)
    flds = module.enabled_fields
    vals = ", ".join(f"'{_lit(f.match_value)}'" for f in flds)
    lines = [
        f"-- 探查_{module.form}取数源（由 syncguard indicator 生成）",
        f"-- 规则源：{os.path.basename(book.path)}「{book.sheet}」",
        f"-- 源表：{job.source_table}",
        "",
        "-- Q0 源表总行数",
        f"SELECT COUNT(*) AS total_rows FROM {job.source_table};",
        "",
        "-- Q1 本模块匹配值分布（只看规则里用到的值）",
        f"SELECT {mf}, COUNT(*) AS rows FROM {job.source_table}",
        f"WHERE {mf} IN ({vals})",
        f"GROUP BY {mf} ORDER BY rows DESC;",
        "",
    ]
    for f in flds:
        lines += [
            f"-- Q2.{f.code} 命中行数 + 取值列空值行数",
            f"SELECT '{_lit(f.code)}' AS field, COUNT(*) AS hit_rows,",
            f"       SUM(CASE WHEN {f.value_col} IS NULL THEN 1 ELSE 0 END) AS null_rows",
            f"FROM {job.source_table} WHERE {mf} = '{_lit(f.match_value)}';",
            "",
        ]
    return "\n".join(lines)


def extract_sql(book: RuleBook, module: RuleModule, job: IndicatorJob) -> str:
    mf = _match_field(module)
    flds = module.enabled_fields
    vals = ", ".join(f"'{_lit(f.match_value)}'" for f in flds)
    head = [
        f"-- 提取_{module.form}（由 syncguard indicator 生成；SELECT 版，可直接用于装载）",
        f"-- 规则源：{os.path.basename(book.path)}「{book.sheet}」",
        f"-- 目标表：{module.target_table}",
        "SELECT",
        f"       t.{job.entity_column} AS {ENTITY_ALIAS},",
        f"       t.{job.time_column} AS {TIME_ALIAS},",
    ]
    body = []
    for i, f in enumerate(flds):
        comma = "," if i < len(flds) - 1 else ""
        body.append(f"       MAX(CASE WHEN t.{mf} = '{_lit(f.match_value)}' "
                    f"THEN t.{f.value_col} END) AS {f.code}{comma}")
    tail = [
        f"FROM {job.source_table} t",
        f"WHERE t.{mf} IN ({vals})",
        f"GROUP BY t.{job.entity_column}, t.{job.time_column}",
    ]
    return "\n".join(head + body + tail) + "\n"


def plan_md(book: RuleBook, module: RuleModule, job: IndicatorJob) -> str:
    lines = [
        f"# 指标提取方案_{module.form}",
        "",
        f"- 规则源：`{os.path.basename(book.path)}`「{book.sheet}」",
        f"- 源表：`{job.source_table}`（患者列 {job.entity_column} → {ENTITY_ALIAS}，"
        f"时间列 {job.time_column} → {TIME_ALIAS}）",
        f"- 目标表：`{module.target_table}`",
        "",
        "## 一、字段口径表（来自规则表，可追溯到 Excel 行号）",
        "",
        "| 规则行 | 字段编码 | 字段名称 | 类型 | 匹配字段 | 匹配值 | 取值列 | 是否开发 |",
        "|---:|---|---|---|---|---|---|---|",
    ]
    for f in module.fields:
        lines.append(
            f"| {f.row_no} | {f.code} | {f.name} | {f.dtype} | {f.match_field} | "
            f"{f.match_value} | {f.value_col} | {'是' if f.enabled else '否'} |")
    lines += ["", "## 二、未覆盖项（是否开发 = 否，不纳入提取）", ""]
    if module.skipped_fields:
        for f in module.skipped_fields:
            tail = f"：{f.note}" if f.note else ""
            lines.append(f"- 第 {f.row_no} 行 `{f.code}` {f.name}{tail}")
    else:
        lines.append("（无）")
    lines += ["", "## 三、待确认", "", "（无）", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ 状态存取
def _save_state(db: Db, job_name: str, disease: str, module: RuleModule,
                status: str, loaded_rows: int | None = None,
                detail: dict | None = None) -> None:
    with db.transaction():
        db.execute("DELETE FROM ctl_indicator WHERE job=? AND form=?", (job_name, module.form))
        db.execute(
            "INSERT INTO ctl_indicator(job, form, disease, target_table, field_count, "
            "status, loaded_rows, detail, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (job_name, module.form, disease, module.target_table,
             len(module.enabled_fields), status, loaded_rows,
             json.dumps(detail or {}, ensure_ascii=False), control.now()))


def _states(db: Db, job_name: str) -> dict[str, dict]:
    return {r["form"]: r for r in db.rows(
        "SELECT * FROM ctl_indicator WHERE job=?", (job_name,))}


def _detail_of(row: dict) -> dict:
    try:
        return json.loads(row.get("detail") or "{}")
    except Exception:
        return {}


# ------------------------------------------------------------------ 对外操作
def do_scan(job: IndicatorJob) -> dict:
    """读规则表，把模块登记进 ctl_indicator（已存在的保留状态）。"""
    book = parse_rules(job.rules_file, job.rules_sheet)
    tgt = Db(job.target_dsn)
    try:
        control.ensure_control(tgt)
        states = _states(tgt, job.name)
        for m in book.modules:
            if m.form not in states:
                _save_state(tgt, job.name, book.sheet, m, "todo")
    finally:
        tgt.close()
    return list_modules(job)


def list_modules(job: IndicatorJob) -> dict:
    """规则表里的模块 + ctl_indicator 里的状态（没状态就是 todo）。"""
    book = parse_rules(job.rules_file, job.rules_sheet)
    tgt = Db(job.target_dsn)
    try:
        control.ensure_control(tgt)
        states = _states(tgt, job.name)
    finally:
        tgt.close()
    items = []
    for m in book.modules:
        st = states.get(m.form) or {}
        detail = _detail_of(st)
        items.append({
            "form": m.form,
            "target_table": m.target_table,
            "field_count": len(m.fields),
            "enabled_count": len(m.enabled_fields),
            "skipped_count": len(m.skipped_fields),
            "status": st.get("status") or "todo",
            "loaded_rows": st.get("loaded_rows"),
            "updated_at": str(st.get("updated_at") or ""),
            "checks": detail.get("checks") or [],
        })
    return {"job": job.name, "sheet": book.sheet, "items": items}


def module_detail(job: IndicatorJob, form: str) -> dict:
    book = parse_rules(job.rules_file, job.rules_sheet)
    m = book.module(form)
    tgt = Db(job.target_dsn)
    try:
        control.ensure_control(tgt)
        st = tgt.one("SELECT * FROM ctl_indicator WHERE job=? AND form=?",
                     (job.name, form)) or {}
    finally:
        tgt.close()
    detail = _detail_of(st)
    return {
        "job": job.name, "sheet": book.sheet, "form": m.form,
        "target_table": m.target_table,
        "status": st.get("status") or "todo",
        "loaded_rows": st.get("loaded_rows"),
        "updated_at": str(st.get("updated_at") or ""),
        "fields": [{
            "row_no": f.row_no, "code": f.code, "name": f.name, "dtype": f.dtype,
            "match_field": f.match_field, "match_value": f.match_value,
            "value_col": f.value_col, "enabled": f.enabled, "note": f.note,
        } for f in m.fields],
        "checks": detail.get("checks") or [],
        "artifacts": detail.get("artifacts") or {},
    }


def do_scaffold(job: IndicatorJob, form: str) -> dict:
    book = parse_rules(job.rules_file, job.rules_sheet)
    m = book.module(form)
    outdir = os.path.join(job.run_dir, "indicators", book.sheet, m.form)
    os.makedirs(outdir, exist_ok=True)
    paths = {
        "dir": outdir,
        "probe": os.path.join(outdir, f"探查_{m.form}取数源.sql"),
        "extract": os.path.join(outdir, f"提取_{m.form}.sql"),
        "plan": os.path.join(outdir, f"方案_{m.form}.md"),
    }
    with open(paths["probe"], "w", encoding="utf-8") as f:
        f.write(probe_sql(book, m, job))
    with open(paths["extract"], "w", encoding="utf-8") as f:
        f.write(extract_sql(book, m, job))
    with open(paths["plan"], "w", encoding="utf-8") as f:
        f.write(plan_md(book, m, job))
    tgt = Db(job.target_dsn)
    try:
        control.ensure_control(tgt)
        _save_state(tgt, job.name, book.sheet, m, "scaffolded", None, {"artifacts": paths})
    finally:
        tgt.close()
    return {"form": m.form, "status": "scaffolded", "artifacts": paths}


def _sql_type(kind: str, dtype: str) -> str:
    dt = (dtype or "").strip().lower()
    if dt in ("numeric", "number", "float", "decimal", "real"):
        return "DOUBLE PRECISION" if kind == "postgres" else "REAL"
    if dt in ("int", "integer", "bigint"):
        return "BIGINT" if kind == "postgres" else "INTEGER"
    return "TEXT"


def do_load(job: IndicatorJob, form: str) -> dict:
    book = parse_rules(job.rules_file, job.rules_sheet)
    m = book.module(form)
    sql = extract_sql(book, m, job)
    src = Db(job.source_dsn)
    tgt = Db(job.target_dsn)
    try:
        rows = src.rows(sql)
        cols = [ENTITY_ALIAS, TIME_ALIAS] + [f.code for f in m.enabled_fields]
        ddl = ", ".join(
            [f"{ENTITY_ALIAS} TEXT", f"{TIME_ALIAS} TEXT"] +
            [f"{f.code} {_sql_type(tgt.kind, f.dtype)}" for f in m.enabled_fields])
        tgt.execute(f"DROP TABLE IF EXISTS {m.target_table}")
        tgt.execute(f"CREATE TABLE {m.target_table} ({ddl})")
        if rows:
            vals = [tuple(r.get(c) for c in cols) for r in rows]
            tgt.bulk_write(f"INSERT INTO {m.target_table} ({', '.join(cols)})",
                           "", len(cols), vals)
        control.ensure_control(tgt)
        _save_state(tgt, job.name, book.sheet, m, "loaded", len(rows))
        return {"form": m.form, "status": "loaded", "rows": len(rows),
                "target_table": m.target_table}
    finally:
        src.close()
        tgt.close()


def do_verify(job: IndicatorJob, form: str) -> dict:
    book = parse_rules(job.rules_file, job.rules_sheet)
    m = book.module(form)
    src = Db(job.source_dsn)
    tgt = Db(job.target_dsn)
    checks: list[dict] = []
    total = 0
    try:
        total = tgt.scalar(f"SELECT COUNT(*) FROM {m.target_table}")
        if total is None:
            raise IndicatorError(f"目标表不存在：{m.target_table}（先 --do load）")

        for f in m.enabled_fields:
            n_null = tgt.scalar(
                f"SELECT COUNT(*) FROM {m.target_table} WHERE {f.code} IS NULL") or 0
            rate = (1 - n_null / total) if total else 0.0
            checks.append({
                "check": f"非空率 · {f.code}（{f.name}）",
                "status": "FAIL" if (total > 0 and n_null >= total) else "PASS",
                "detail": f"非空 {total - n_null} / {total}（{rate * 100:.1f}%）"})

        keys = ", ".join(job.key)
        dup = tgt.scalar(
            f"SELECT COUNT(*) FROM (SELECT {keys} FROM {m.target_table} "
            f"GROUP BY {keys} HAVING COUNT(*) > 1) x") or 0
        checks.append({"check": "主键重复", "status": "PASS" if dup == 0 else "FAIL",
                       "detail": f"键 ({keys}) 重复 {dup} 组"})

        esql = extract_sql(book, m, job)
        expected = src.scalar(f"SELECT COUNT(*) FROM ({esql}) x") or 0
        checks.append({"check": "行数对账",
                       "status": "PASS" if expected == total else "FAIL",
                       "detail": f"源 {expected} 行 · 目标 {total} 行 · 差 {total - expected}"})
    finally:
        src.close()
        tgt.close()

    passed = all(c["status"] == "PASS" for c in checks)
    status = "verified" if passed else "failed"
    tgt2 = Db(job.target_dsn)
    try:
        control.ensure_control(tgt2)
        _save_state(tgt2, job.name, book.sheet, m, status, total, {"checks": checks})
    finally:
        tgt2.close()
    return {"form": m.form, "status": status, "passed": passed,
            "checks": checks, "rows": total}
