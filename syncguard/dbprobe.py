"""连库先探：对象在不在、属主是谁、当前账号能不能改 —— DDL 之前先问清楚。

为什么要有这个模块
------------------
PostgreSQL 的 DDL 有个坑：`CREATE INDEX IF NOT EXISTS ix ON t(...)` 即使在索引已存在时，
**也会先做表属主检查** → 非属主账号直接 42501（`必须是表 t 的属主`）。
`ALTER TABLE` / `COMMENT ON` / `DROP TABLE` / `CREATE OR REPLACE VIEW` 同样要属主。

现实里的库很少是「应用账号自己建的」：DBA 预建、历史遗留、别的账号建的……
所以不假设「表一定是我建的」，而是：

1. 连库后先解析一遍（`relation()` / `can()` / `can_create_in_schema()` / `env_summary()`）——
   对象是否存在、属主是谁、当前账号有哪些权限；
2. `apply_ddl()` 逐条决定：对象已存在 → 跳过（不靠 IF NOT EXISTS）；缺对象又没权限 →
   不抛裸 42501，而是留一条 `denied` 记录，写明「缺什么 / 属主是谁 / 让谁跑哪条 SQL」；
3. 调用方（`engine.init_all` / 映射 DDL / 控制表 / 模拟数据）把 `denied` 变成
   `DdlPermissionError` —— 页面和命令行都能直接照着修。
"""
from __future__ import annotations

import re

from syncguard.db import Db

# 权限位（诊断 / 提示用）
PRIVS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

_RE_CREATE_TABLE = re.compile(
    r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][\w$.\"]*)", re.I)
_RE_CREATE_INDEX = re.compile(
    r"^\s*CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][\w$\"]*)\s+"
    r"ON\s+([A-Za-z_][\w$.\"]*)", re.I)


class DdlPermissionError(RuntimeError):
    """缺对象、但当前账号没权限补（多半是表不是当前账号建的）。

    str(e) 就是给人看的修复指引（属主是谁、该让谁执行哪条 SQL）。
    """


# ------------------------------------------------------------------ 探测
def relation(db: Db, name: str) -> dict | None:
    """解析一个关系（表 / 视图 / 物化视图 / 索引 / 序列）；不存在返回 None。

    返回 {schema, name, kind, owner, is_owner, oid}
      kind: r 表 / p 分区表 / v 视图 / m 物化视图 / i 索引 / S 序列
      is_owner: 当前账号是不是属主（pg_has_role 口径，含角色成员继承，与 PG 的属主检查一致）
    """
    row = db.one(
        "SELECT n.nspname AS schema, c.relname AS name, c.relkind AS kind,"
        "       pg_get_userbyid(c.relowner) AS owner,"
        "       pg_has_role(current_user, c.relowner, 'USAGE') AS is_owner,"
        "       c.oid AS oid"
        "  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE c.oid = to_regclass(?)", (name,))
    return dict(row) if row else None


def current_user(db: Db) -> str:
    return str(db.scalar("SELECT current_user") or "")


def can(db: Db, name: str, priv: str) -> bool:
    """当前账号对 name 有没有某个权限（SELECT / INSERT / UPDATE / DELETE / TRUNCATE …）；对象不存在 → False。"""
    return bool(db.scalar(
        "SELECT has_table_privilege(current_user, to_regclass(?), ?)", (name, priv)))


def table_privileges(db: Db, name: str) -> dict:
    """当前账号对 name 的权限位：{select, insert, update, delete, truncate, ...}；对象不存在 → {}。"""
    if relation(db, name) is None:
        return {}
    return {p.lower(): can(db, name, p) for p in PRIVS}


def can_create_in_schema(db: Db, table: str) -> bool:
    """当前账号能不能在 table 所在 schema 里建表（schema 不存在 / 没权限 → False）。"""
    schema = table.split(".", 1)[0] if "." in table else ""
    try:
        if schema:
            return bool(db.scalar(
                "SELECT has_schema_privilege(current_user, ?, 'CREATE')", (schema,)))
        return bool(db.scalar(
            "SELECT has_schema_privilege(current_user, current_schema(), 'CREATE')"))
    except Exception:
        return False


def env_summary(db: Db) -> dict:
    """连上库之后的概况：当前账号 / 默认 schema / 能不能在该 schema 里建表。"""
    schema = str(db.scalar("SELECT current_schema()") or "")
    can_create = False
    if schema:
        try:
            can_create = bool(db.scalar(
                "SELECT has_schema_privilege(current_user, ?, 'CREATE')", (schema,)))
        except Exception:
            can_create = False
    return {"current_user": current_user(db), "schema": schema, "can_create": can_create}


def require_owner(db: Db, name: str, action: str = "修改") -> None:
    """DROP / 重建这类必须属主才能做的动作：先探一下，不是属主就直接抛清楚的错（而不是 PG 的 42501）。"""
    info = relation(db, name)
    if info is None or info.get("is_owner"):
        return
    user = current_user(db)
    owner = info.get("owner") or "?"
    raise DdlPermissionError(
        f"不能{action} {name}：属主是 {owner}，当前账号 {user} 不是属主。\n"
        f"  让属主（{owner}）执行，或把对象交给当前账号：ALTER TABLE {name} OWNER TO {user};")


# ------------------------------------------------------------------ 自适应 DDL 执行
def _rec(sql: str, obj: str, kind: str, status: str, message: str) -> dict:
    return {"sql": sql, "object": obj, "kind": kind, "status": status, "message": message}


def apply_ddl(db: Db, stmts: list[str]) -> list[dict]:
    """按「先探测、再执行」跑一组 DDL。

    每条返回 {sql, object, kind, status, message}：
      created  这次建了
      exists   已存在 → 跳过（不再依赖 IF NOT EXISTS：PG 建索引即使已存在也会查属主 → 42501）
      denied   缺对象但没权限 → 不抛异常，message 写清「缺什么 / 属主是谁 / 让谁跑哪条 SQL」
    """
    user = current_user(db)
    out: list[dict] = []
    for stmt in stmts:
        m_idx = _RE_CREATE_INDEX.match(stmt)
        if m_idx:
            idx, tbl = m_idx.group(1), m_idx.group(2)
            if relation(db, idx) is not None:
                out.append(_rec(stmt, idx, "index", "exists", f"索引已存在，跳过：{idx}"))
                continue
            try:
                db.execute(stmt)
                out.append(_rec(stmt, idx, "index", "created", f"已建索引：{idx}"))
            except Exception as e:
                if getattr(e, "pgcode", None) != "42501":
                    raise
                info = relation(db, tbl) or {}
                owner = info.get("owner") or "?"
                out.append(_rec(
                    stmt, idx, "index", "denied",
                    f"缺索引 {idx}，但表 {tbl} 的属主是 {owner}，当前账号 {user} 不是属主，建不了。\n"
                    f"  让属主（{owner}）执行：{stmt}\n"
                    f"  或把表交给当前账号：ALTER TABLE {tbl} OWNER TO {user};"))
            continue

        m_tbl = _RE_CREATE_TABLE.match(stmt)
        if m_tbl:
            tbl = m_tbl.group(1)
            if relation(db, tbl) is not None:
                out.append(_rec(stmt, tbl, "table", "exists", f"表已存在，跳过：{tbl}"))
                continue
            try:
                db.execute(stmt)
                out.append(_rec(stmt, tbl, "table", "created", f"已建表：{tbl}"))
            except Exception as e:
                if getattr(e, "pgcode", None) != "42501":
                    raise
                out.append(_rec(
                    stmt, tbl, "table", "denied",
                    f"表 {tbl} 不存在，但当前账号 {user} 在它所在 schema 没有 CREATE 权限，建不了。\n"
                    f"  请让 schema 属主授权：GRANT USAGE, CREATE ON SCHEMA <schema> TO {user};"))
            continue

        # 其它语句（ALTER / COMMENT / DROP …）：直接跑，42501 记成 denied
        try:
            db.execute(stmt)
            out.append(_rec(stmt, "", "other", "created", ""))
        except Exception as e:
            if getattr(e, "pgcode", None) != "42501":
                raise
            out.append(_rec(stmt, "", "other", "denied",
                            f"当前账号 {user} 没有权限执行：{stmt}"))
    return out


def denied(results: list[dict]) -> list[dict]:
    return [r for r in results if r.get("status") == "denied"]


def raise_if_denied(results: list[dict]) -> None:
    """把 denied 记录汇总成一句能照着做的 DdlPermissionError；没有 denied 就什么也不做。"""
    bad = denied(results)
    if bad:
        raise DdlPermissionError("\n".join(r["message"] for r in bad))
