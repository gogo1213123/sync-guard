"""可视化查询：按「表名 + 字段」取数（只读）。

用户只提供 连接名 / 表名 / 字段名 / 行数上限，不写 SQL。安全模型：

1. 表名、字段名必须命中数据库元数据里的真实对象（白名单），不是把输入拼进 SQL；
2. 标识符按方言加引号并转义（PostgreSQL 用双引号，MySQL 用反引号）；
3. LIMIT 由服务端夹紧到 1..MAX_LIMIT；
4. 连接本身只读：PostgreSQL 用只读会话并设 statement_timeout，
   MySQL 只执行这里构造的 SELECT。
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import decimal
import time
from typing import Any, Sequence
from urllib.parse import unquote, urlsplit

from syncguard import dialect as dg

MAX_LIMIT = 1000
DEFAULT_LIMIT = 100
STATEMENT_TIMEOUT_MS = 15000


class QueryError(RuntimeError):
    """可以直接展示给用户的错误；status 用于 HTTP 状态码。"""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _connect_failed(label: str, e: Exception) -> "QueryError":
    """把连接异常（含中文 Windows 上 PG 的 GBK 报错）翻成可读文本。"""
    text = dg.decode_driver_error(e) or str(e).strip() or type(e).__name__
    return QueryError(f"{label} 连接失败：{text}", status=502)


def _q(kind: str, ident: str) -> str:
    """按方言给标识符加引号并转义。"""
    if kind == "mysql":
        return "`" + ident.replace("`", "``") + "`"
    return '"' + ident.replace('"', '""') + '"'


@contextlib.contextmanager
def _open(dsn: str):
    """打开一个只读连接，yield (kind, connection)。"""
    d = dg.detect(dsn)

    if d.name == "postgres":
        try:
            import psycopg2
        except ImportError as e:
            raise QueryError("缺少驱动 psycopg2：pip install psycopg2-binary") from e
        try:
            conn = psycopg2.connect(dsn)
        except Exception as e:
            raise _connect_failed("PostgreSQL", e) from None
        try:
            conn.set_session(readonly=True, autocommit=True)
            with conn.cursor() as cur:
                cur.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
            yield "postgres", conn
        finally:
            conn.close()
        return

    if d.name == "mysql":
        try:
            import pymysql
        except ImportError as e:
            raise QueryError("缺少驱动 pymysql：pip install pymysql") from e
        u = urlsplit(dsn)
        try:
            conn = pymysql.connect(
                host=u.hostname or "127.0.0.1", port=u.port or 3306,
                user=unquote(u.username or ""), password=unquote(u.password or ""),
                database=(u.path or "/").lstrip("/") or None,
                connect_timeout=5, read_timeout=STATEMENT_TIMEOUT_MS // 1000,
                charset="utf8mb4")
        except Exception as e:
            raise _connect_failed("MySQL", e) from None
        try:
            conn.autocommit(True)
            yield "mysql", conn
        finally:
            conn.close()
        return

    raise QueryError(f"不支持的数据库类型：{d.name}")


def _table_rows(kind: str, conn, with_privilege: bool = True) -> list[dict]:
    """列出表 / 视图。

    PostgreSQL 下 ``with_privilege=True``（默认）只看当前账号有 SELECT 权限的：
    否则「表列得出来、字段读不到」（information_schema.columns 会按权限过滤成 0 列），
    界面只能显示成「这张表没有读到字段」，很误导。
    """
    if kind == "postgres":
        cur = conn.cursor()
        priv = ("  AND has_table_privilege(current_user, c.oid, 'SELECT') "
                if with_privilege else "")
        cur.execute(
            "SELECT n.nspname, c.relname, "
            "       CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned' "
            "            WHEN 'v' THEN 'view' WHEN 'm' THEN 'matview' ELSE 'other' END "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r','p','v','m') "
            "  AND n.nspname NOT IN ('pg_catalog','information_schema') "
            "  AND n.nspname NOT LIKE 'pg_toast%' " + priv +
            "ORDER BY (n.nspname <> 'public'), n.nspname, c.relname")
        rows = cur.fetchall()
        cur.close()
        return [{"schema": s, "name": n, "kind": k, "display": f"{s}.{n}"} for s, n, k in rows]

    cur = conn.cursor()
    cur.execute(
        "SELECT table_schema, table_name, table_type FROM information_schema.tables "
        "WHERE table_schema = DATABASE() ORDER BY table_name")
    rows = cur.fetchall()
    cur.close()
    return [{"schema": s, "name": n, "display": n,
             "kind": "view" if str(t).upper().startswith("VIEW") else "table"}
            for s, n, t in rows]


def _column_rows(kind: str, conn, t: dict) -> list[dict]:
    cur = conn.cursor()
    if kind == "postgres":
        cur.execute(
            "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (t["schema"], t["name"]))
    else:
        cur.execute(
            "SELECT column_name, column_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = %s ORDER BY ordinal_position",
            (t["name"],))
    rows = cur.fetchall()
    cur.close()
    return [{"name": n, "type": ty, "nullable": nb} for n, ty, nb in rows]


def _key_rows(kind: str, conn, t: dict) -> dict:
    """识别主键与唯一索引：{"primary_key": [...], "unique_keys": [[...], ...]}。

    顺序即索引列顺序；表达式索引、部分索引（WHERE）不算，因为它们不能直接给 ON CONFLICT 用。
    """
    cur = conn.cursor()
    if kind == "postgres":
        cur.execute(
            "SELECT i.indisprimary, ic.relname, i.indnkeyatts, "
            "       ARRAY(SELECT a.attname "
            "               FROM unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord) "
            "               JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum "
            "              WHERE k.ord <= i.indnkeyatts "
            "              ORDER BY k.ord) AS cols "
            "FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indrelid "
            "JOIN pg_class ic ON ic.oid = i.indexrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE i.indisunique AND i.indisvalid AND i.indpred IS NULL "
            "  AND n.nspname = %s AND c.relname = %s "
            "ORDER BY i.indisprimary DESC, ic.relname",
            (t["schema"], t["name"]))
        rows = cur.fetchall()
        cur.close()
        primary: list[str] = []
        uniques: list[list[str]] = []
        for is_pk, _name, nkey, cols in rows:
            cols = [str(c) for c in (cols or [])]
            if len(cols) != int(nkey or 0) or not cols:
                continue
            if is_pk:
                if not primary:
                    primary = cols
            else:
                uniques.append(cols)
        return {"primary_key": primary, "unique_keys": uniques}

    cur.execute(
        "SELECT index_name, seq_in_index, column_name FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name = %s AND non_unique = 0 "
        "ORDER BY index_name, seq_in_index",
        (t["name"],))
    rows = cur.fetchall()
    cur.close()
    by_index: dict[str, list] = {}
    for name, _seq, col in rows:
        by_index.setdefault(str(name), []).append(col)
    primary = [str(c) for c in by_index.pop("PRIMARY", []) if c]
    uniques = [[str(c) for c in cols if c] for cols in by_index.values()]
    uniques = [cols for cols in uniques if cols]
    return {"primary_key": primary, "unique_keys": uniques}


def _resolve_table(kind: str, conn, ref: str) -> dict:
    ref = (ref or "").strip()
    if not ref:
        raise QueryError("表名不能为空")
    tables = _table_rows(kind, conn)
    hit = [t for t in tables if t["display"] == ref] or [t for t in tables if t["name"] == ref]
    if not hit:
        if kind == "postgres":
            # 表存在但当前账号没有 SELECT：明确说「没权限」，别说成「没有字段」
            hidden = [t for t in _table_rows(kind, conn, with_privilege=False)
                      if t["display"] == ref or t["name"] == ref]
            if hidden:
                name = hidden[0]["display"]
                owner = ""
                try:
                    cur = conn.cursor()
                    cur.execute("SELECT pg_get_userbyid(relowner) FROM pg_class "
                                "WHERE oid = to_regclass(%s)", (name,))
                    row = cur.fetchone()
                    cur.close()
                    owner = f"，属主 {row[0]}" if row and row[0] else ""
                except Exception:
                    pass
                raise QueryError(
                    f"没有 SELECT 权限：{name}（表存在，但当前数据库账号读不到{owner}；"
                    f"请让 DBA 授权 SELECT，或换一个能读到它的连接）", status=403)
        raise QueryError(f"表不存在：{ref}", status=404)
    if len(hit) > 1:
        cand = "、".join(t["display"] for t in hit[:5])
        raise QueryError(f"有多个同名表，请写成 schema.表名：{cand}")
    return hit[0]


OPS = ("=", "!=", ">", ">=", "<", "<=", "contains", "is_null", "not_null")
_NO_VALUE_OPS = ("is_null", "not_null")


def _escape_like(v: str) -> str:
    """LIKE 转义：用 '!' 当转义符，避免反斜杠在三种方言里写法不一。"""
    return v.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _build_where(kind: str, columns: list[str], filters: Sequence[dict] | None):
    """[{field, op, value}] → (where 子句列表, 参数列表)。字段白名单 + 值全部走占位符。"""
    clauses: list[str] = []
    params: list = []
    ph = "%s"
    for i, f in enumerate(filters or [], 1):
        if not isinstance(f, dict):
            raise QueryError(f"第 {i} 个条件格式不对")
        name = str(f.get("field") or "").strip()
        op = str(f.get("op") or "=").strip().lower()
        if not name:
            raise QueryError(f"第 {i} 个条件没有选字段")
        if name not in columns:
            raise QueryError(f"条件字段不存在：{name}")
        if op not in OPS:
            raise QueryError(f"不支持的条件运算符：{op}")
        q = _q(kind, name)
        if op == "is_null":
            clauses.append(f"{q} IS NULL")
            continue
        if op == "not_null":
            clauses.append(f"{q} IS NOT NULL")
            continue
        val = f.get("value")
        if val is None or str(val) == "":
            raise QueryError(f"条件「{name} {op}」缺少值")
        if op == "contains":
            # 数值/日期列不能直接 LIKE（PG: bigint ~~ text 报操作符不存在）→ 先转文本
            cast = "CHAR" if kind == "mysql" else "TEXT"
            clauses.append(f"CAST({q} AS {cast}) LIKE {ph} ESCAPE '!'")
            params.append("%" + _escape_like(str(val)) + "%")
        else:
            clauses.append(f"{q} {op} {ph}")
            params.append(str(val))
    return clauses, params


def _select(kind: str, conn, t: dict, fields: list[str], limit: int,
            where: list[str] | None = None, params: list | None = None):
    cols_sql = ", ".join(_q(kind, f) for f in fields)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    args = list(params or []) + [limit + 1]
    if kind == "postgres":
        sql = (f"SELECT {cols_sql} FROM {_q(kind, t['schema'])}.{_q(kind, t['name'])}"
               f"{where_sql} LIMIT %s")
    else:
        sql = f"SELECT {cols_sql} FROM {_q(kind, t['name'])}{where_sql} LIMIT %s"
    cur = conn.cursor()
    cur.execute(sql, tuple(args))
    rows = cur.fetchall()
    cur.close()
    truncated = len(rows) > limit
    rows = rows[:limit]
    return [[_jsonable(v) for v in r] for r in rows], truncated


def _jsonable(v: Any) -> Any:
    """把驱动返回的类型转成前端能吃的 JSON 值。"""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<binary {len(bytes(v))} bytes>"
    return str(v)


def list_tables(dsn: str) -> list[dict]:
    """列出可见的表 / 视图。"""
    with _open(dsn) as (kind, conn):
        return _table_rows(kind, conn)


def list_columns(dsn: str, table: str) -> dict:
    """列出某张表的字段（顺序即建表顺序）+ 识别出的主键 / 唯一索引。"""
    with _open(dsn) as (kind, conn):
        t = _resolve_table(kind, conn, table)
        out = {"table": t["display"], "columns": _column_rows(kind, conn, t)}
        out.update(_key_rows(kind, conn, t))
        return out


def select_rows(dsn: str, table: str, fields: Sequence[str] | None = None,
                limit: int = DEFAULT_LIMIT, filters: Sequence[dict] | None = None) -> dict:
    """按表名 + 字段名取数（可带条件）。

    fields 为空表示全部字段；limit 夹紧到 1..MAX_LIMIT；
    filters 形如 [{field, op, value}]，op 见 OPS，多个条件之间是 AND。
    """
    t0 = time.perf_counter()
    try:
        n = int(limit)
    except (TypeError, ValueError):
        raise QueryError("行数上限必须是整数") from None
    n = max(1, min(MAX_LIMIT, n))

    with _open(dsn) as (kind, conn):
        t = _resolve_table(kind, conn, table)
        all_cols = [c["name"] for c in _column_rows(kind, conn, t)]
        wanted: list[str] = []
        for f in fields or []:
            s = str(f).strip()
            if s and s not in wanted:
                wanted.append(s)
        if not wanted:
            wanted = all_cols
        bad = [f for f in wanted if f not in all_cols]
        if bad:
            raise QueryError(
                f"字段不存在：{', '.join(bad)}（表 {t['display']} 共 {len(all_cols)} 个字段）")
        where, params = _build_where(kind, all_cols, filters)
        rows, truncated = _select(kind, conn, t, wanted, n, where, params)

    return {
        "table": t["display"],
        "columns": wanted,
        "rows": rows,
        "row_count": len(rows),
        "limit": n,
        "truncated": truncated,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
