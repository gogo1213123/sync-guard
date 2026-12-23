"""数据报表：白名单只读查询（v1.8.0 BI 报表雏形）。

报表定义放在 <repo>/reports/*.yaml：

    name: dept_visit_report
    title: 科室就诊量 Top 10
    description: 按科室汇总的门诊就诊量与费用合计
    source:
      dsn: postgresql://syncguard@127.0.0.1:5432/syncguard_dst   # 统一指向本机 PG 目标库
      table: dm_visit_dept
    columns: [dept_code, visit_cnt, amount_sum]
    order_by: visit_cnt
    order: desc
    limit: 10

（dsn 也可写 sqlite:/// 相对路径，仅用于测试 / 本地临时库，相对路径以该 yaml 所在目录为基准。）

可选 group_by + metrics（复用 aggregate 的白名单聚合函数 count/sum/avg/min/max）：

    group_by: [dept_code]
    metrics:
      - {name: visit_cnt, fn: count, column: "*"}
      - {name: amount_sum, fn: sum, column: amount}

分组模式下输出列固定为 group_by + metrics 的名字，不需要再写 columns。

安全边界
--------
- 表名 / 列名 / 别名 / order_by 一律先过 ^[A-Za-z_][A-Za-z0-9_]*$，再才拼进 SQL；
- order_by 必须是输出列之一，order 只能是 asc / desc；
- limit 默认 50，硬上限 200（超上限夹到 200，<=0 直接报错）；
- 不接受任何调用方传入的 SQL 片段，不存在白名单之外的字符串拼装入口。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import yaml

from syncguard.aggregate import FNS, Metric
from syncguard.config import _resolve_dsn
from syncguard.db import Db

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
ORDERS = ("asc", "desc")


class ReportError(RuntimeError):
    """报表定义 / 参数不合法，或数据源不可用。"""


class ReportNotFound(ReportError):
    """报表名合法但在 reports 目录里找不到对应定义（API 映射为 404）。"""


@dataclass
class ReportDef:
    path: str
    name: str
    title: str
    description: str
    source_dsn: str
    source_table: str
    columns: list[str]
    order_by: str
    order: str = "desc"
    limit: int = DEFAULT_LIMIT
    group_by: list[str] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)


# ---------------- 校验 ----------------
def _ident(value, what: str) -> str:
    s = "" if value is None else str(value).strip()
    if not IDENT_RE.match(s):
        raise ReportError(
            f"{what} 不是合法标识符：{value!r}（只允许字母/数字/下划线，且不能以数字开头）")
    return s


def check_name(name) -> str:
    """报表名：禁止路径穿越（只允许字母/数字/下划线/短横线，且不以短横线开头）。"""
    s = name.strip() if isinstance(name, str) else ""
    if not s or not NAME_RE.match(s):
        raise ReportError(f"非法报表名：{name!r}（禁止路径穿越，只允许字母/数字/下划线/短横线）")
    return s


def _coerce_limit(value, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        n = int(value)
    except (TypeError, ValueError) as e:
        raise ReportError(f"limit 必须是整数：{value!r}") from e
    if n < 1:
        raise ReportError(f"limit 必须 >= 1：{n}")
    return min(n, MAX_LIMIT)


# ---------------- 读取定义 ----------------
def load_report(path: str) -> ReportDef:
    """读取并校验一份报表 yaml；任何不合规都抛 ReportError。"""
    path = os.path.abspath(path)
    fn = os.path.basename(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise ReportError(f"找不到报表定义：{path}") from e
    except yaml.YAMLError as e:
        raise ReportError(f"报表定义不是合法 YAML：{fn}：{e}") from e
    if not isinstance(raw, dict):
        raise ReportError(f"报表定义应为映射（key: value）：{fn}")
    base = os.path.dirname(path)

    name = check_name(str(raw.get("name") or os.path.splitext(fn)[0]).strip())
    title = str(raw.get("title") or name).strip() or name
    description = str(raw.get("description") or "").strip()

    src = raw.get("source")
    if not isinstance(src, dict) or not src.get("dsn") or not src.get("table"):
        raise ReportError(f"{fn} 缺少 source.dsn / source.table")
    table = _ident(src.get("table"), f"{fn} source.table")
    dsn = _resolve_dsn(str(src.get("dsn")).strip(), base)

    group_by_raw = raw.get("group_by") or []
    metrics_raw = raw.get("metrics") or []
    if not isinstance(group_by_raw, list) or not isinstance(metrics_raw, list):
        raise ReportError(f"{fn} 的 group_by / metrics 必须是列表")
    group_by = [_ident(g, f"{fn} group_by") for g in group_by_raw]

    metrics: list[Metric] = []
    for i, m in enumerate(metrics_raw):
        if not isinstance(m, dict):
            raise ReportError(f"{fn} metrics[{i}] 必须是映射（name / fn / column）")
        fn_name = str(m.get("fn") or "").strip().lower()
        if fn_name not in FNS:
            raise ReportError(
                f"{fn} metrics[{i}] 不支持的聚合函数：{fn_name or '(空)'}（支持 {'/'.join(sorted(FNS))}）")
        mname = _ident(m.get("name"), f"{fn} metrics[{i}].name")
        mcol = str(m.get("column") or "*").strip()
        if mcol != "*":
            mcol = _ident(mcol, f"{fn} metrics[{i}].column")
        metrics.append(Metric(name=mname, fn=fn_name, column=mcol))

    if group_by or metrics:
        if not group_by:
            raise ReportError(f"{fn} 使用 metrics 时必须同时提供 group_by")
        if not metrics:
            raise ReportError(f"{fn} 使用 group_by 时必须同时提供 metrics")
        columns = list(group_by) + [m.name for m in metrics]
        if len(set(columns)) != len(columns):
            raise ReportError(f"{fn} 输出列名重复：{columns}")
        if raw.get("columns"):
            if not isinstance(raw["columns"], list):
                raise ReportError(f"{fn} 的 columns 必须是列表")
            for c in raw["columns"]:
                _ident(c, f"{fn} columns")   # 分组模式输出列固定，写了也只做校验
    else:
        cols_raw = raw.get("columns")
        if not isinstance(cols_raw, list) or not cols_raw:
            raise ReportError(f"{fn} 缺少 columns（列白名单，非空列表）")
        columns = [_ident(c, f"{fn} columns") for c in cols_raw]
        if len(set(columns)) != len(columns):
            raise ReportError(f"{fn} columns 有重复列：{columns}")

    order_by = _ident(raw.get("order_by") or columns[0], f"{fn} order_by")
    if order_by not in columns:
        raise ReportError(f"{fn} order_by={order_by} 不在输出列中（可选：{', '.join(columns)}）")
    order = str(raw.get("order") or "desc").strip().lower()
    if order not in ORDERS:
        raise ReportError(f"{fn} order 只能是 asc 或 desc：{raw.get('order')!r}")
    limit = _coerce_limit(raw.get("limit"), DEFAULT_LIMIT)

    return ReportDef(
        path=path, name=name, title=title, description=description,
        source_dsn=dsn, source_table=table, columns=columns,
        order_by=order_by, order=order, limit=limit,
        group_by=group_by, metrics=metrics,
    )


def _report_files(reports_dir: str) -> list[str]:
    if not reports_dir or not os.path.isdir(reports_dir):
        return []
    return [os.path.join(reports_dir, fn) for fn in sorted(os.listdir(reports_dir))
            if fn.lower().endswith((".yaml", ".yml")) and os.path.isfile(os.path.join(reports_dir, fn))]


def _peek_name(path: str) -> str:
    """只看 yaml 的 name 字段（用于定位文件）；读不出来就退回文件名。"""
    stem = os.path.splitext(os.path.basename(path))[0]
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except Exception:
        return stem
    if isinstance(raw, dict) and raw.get("name"):
        return str(raw["name"]).strip()
    return stem


# ---------------- 对外接口 ----------------
def list_reports(reports_dir: str) -> list[dict]:
    """报表清单 [{name,title,description}]，按 name 排序；单个坏定义跳过，不影响其它报表。"""
    items: list[dict] = []
    seen: set[str] = set()
    for path in _report_files(reports_dir):
        try:
            d = load_report(path)
        except ReportError:
            continue
        if d.name in seen:
            continue
        seen.add(d.name)
        items.append({"name": d.name, "title": d.title, "description": d.description})
    return sorted(items, key=lambda x: x["name"])


def _find_report(name: str, reports_dir: str) -> ReportDef:
    name = check_name(name)
    for path in _report_files(reports_dir):
        if _peek_name(path) == name:
            return load_report(path)       # 命中的定义有问题时直接把具体错误抛给调用方
    raise ReportNotFound(f"报表不存在：{name}")


def build_sql(defn: ReportDef, limit: int | None = None) -> str:
    """白名单拼接 SELECT：只出现校验过的 identifier、asc/desc 和整数 limit。"""
    n = _coerce_limit(limit, defn.limit) if limit is not None else defn.limit
    if defn.metrics:
        selects = list(defn.group_by) + [f"{m.fn.upper()}({m.column}) AS {m.name}" for m in defn.metrics]
        sql = f"SELECT {', '.join(selects)} FROM {defn.source_table}"
        sql += f" GROUP BY {', '.join(defn.group_by)}"
    else:
        sql = f"SELECT {', '.join(defn.columns)} FROM {defn.source_table}"
    sql += f" ORDER BY {defn.order_by} {defn.order.upper()} LIMIT {n}"
    return sql


def _open_db(dsn: str) -> Db:
    if dsn.startswith("sqlite:///"):
        p = dsn[len("sqlite:///"):]
        if not os.path.isfile(p):
            # 只读报表不能因为库文件缺失而顺手建一个空库
            raise ReportError(f"报表数据源不存在：{p}")
    return Db(dsn)


def run_report(name: str, reports_dir: str, limit: int | None = None) -> dict:
    """执行报表，返回 {name,title,description,columns,rows}。

    limit 传了就以传的为准（超 200 夹到 200），不传用 yaml 里的 limit（默认 50）。
    """
    defn = _find_report(name, reports_dir)
    n = _coerce_limit(limit, defn.limit) if limit is not None else defn.limit
    sql = build_sql(defn, n)
    db = _open_db(defn.source_dsn)
    try:
        rows = db.rows(sql)
    finally:
        db.close()
    out_rows = [{c: r.get(c) for c in defn.columns} for r in rows]
    return {
        "name": defn.name,
        "title": defn.title,
        "description": defn.description,
        "columns": list(defn.columns),
        "rows": out_rows,
    }
