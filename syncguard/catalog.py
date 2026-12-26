"""数仓目录：元数据扫描、快照留存、结构漂移检测。

只做"同步对象治理"这一层，不做通用数仓平台：
    - 扫描：库里的表、字段、类型、注释、行数、大小
    - 快照：把某一时刻的结构存下来
    - 漂移：和上一次快照比，报出加列/删列/改类型/加表/删表

对应台账里的真实故障 P-17：目标端表结构和文档不一致，只能靠跑批报错才发现。
"""
from __future__ import annotations

import datetime as _dt
import uuid

from syncguard import dbprobe
from syncguard.db import Db

DDL = [
    """CREATE TABLE IF NOT EXISTS ctl_catalog_snapshot (
        snap_id       TEXT NOT NULL,
        taken_at      TIMESTAMPTZ NOT NULL,
        db_name       TEXT NOT NULL,
        schema_name   TEXT NOT NULL,
        table_name    TEXT NOT NULL,
        relkind       TEXT,
        row_estimate  BIGINT,
        total_bytes   BIGINT,
        column_count  INTEGER,
        table_comment TEXT,
        PRIMARY KEY (snap_id, schema_name, table_name)
    )""",
    """CREATE TABLE IF NOT EXISTS ctl_catalog_column (
        snap_id     TEXT NOT NULL,
        schema_name TEXT NOT NULL,
        table_name  TEXT NOT NULL,
        ordinal     INTEGER NOT NULL,
        column_name TEXT NOT NULL,
        data_type   TEXT,
        is_nullable TEXT,
        col_default TEXT,
        col_comment TEXT,
        PRIMARY KEY (snap_id, schema_name, table_name, ordinal)
    )""",
    """CREATE TABLE IF NOT EXISTS ctl_schema_drift (
        drift_id    TEXT PRIMARY KEY,
        detected_at TIMESTAMPTZ NOT NULL,
        snap_id     TEXT NOT NULL,
        schema_name TEXT NOT NULL,
        table_name  TEXT NOT NULL,
        change_type TEXT NOT NULL,
        column_name TEXT,
        old_value   TEXT,
        new_value   TEXT
    )""",
]

KIND_MAP = {"r": "表", "p": "分区表", "v": "视图", "m": "物化视图"}

# 目录自身的三张表也要有表和字段注释（"所有表和字段都要有注释"是硬要求）
COMMENTS = {
    "ctl_catalog_snapshot": (
        "数仓目录快照-表级：每次扫描为每张表留一行，用于和历史结构比对",
        {
            "snap_id": "快照号：同一次扫描的所有表共用（S+UTC时间+4位随机后缀）",
            "taken_at": "快照生成时间（timestamptz）",
            "db_name": "被扫描的数据库名",
            "schema_name": "schema 名",
            "table_name": "表名",
            "relkind": "对象类型：表 / 分区表 / 视图 / 物化视图",
            "row_estimate": "PostgreSQL 统计信息里的行数估算（reltuples）",
            "total_bytes": "表及其索引、TOAST 占用的总字节数",
            "column_count": "字段个数",
            "table_comment": "该表的注释文本快照",
        },
    ),
    "ctl_catalog_column": (
        "数仓目录快照-字段级：记录每个字段的序号、类型、可空性、默认值与注释",
        {
            "snap_id": "所属快照号",
            "schema_name": "schema 名",
            "table_name": "表名",
            "ordinal": "字段在表中的位置序号（从 1 开始）",
            "column_name": "字段名",
            "data_type": "字段类型（information_schema 口径）",
            "is_nullable": "是否可空：YES / NO",
            "col_default": "默认值表达式",
            "col_comment": "字段注释文本快照",
        },
    ),
    "ctl_schema_drift": (
        "结构漂移记录：两次快照之间新增/删除表、新增/删除字段、修改字段类型",
        {
            "drift_id": "漂移记录 ID（uuid hex）",
            "detected_at": "发现时间（timestamptz）",
            "snap_id": "本次快照号",
            "schema_name": "schema 名",
            "table_name": "表名",
            "change_type": "变更类型：TABLE_ADDED / TABLE_REMOVED / COLUMN_ADDED / "
                           "COLUMN_REMOVED / TYPE_CHANGED",
            "column_name": "涉及的字段名，表级变更为空",
            "old_value": "变更前的值（旧类型）",
            "new_value": "变更后的值（新类型）",
        },
    ),
}


def _lit(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def ensure_catalog(db: Db) -> None:
    if db.kind != "postgres":
        raise RuntimeError("数仓目录只支持 PostgreSQL")
    dbprobe.raise_if_denied(dbprobe.apply_ddl(db, DDL))
    for table, (tcomment, cols) in COMMENTS.items():
        try:
            db.execute(f"COMMENT ON TABLE {table} IS {_lit(tcomment)}")
            for col, text in cols.items():
                db.execute(f"COMMENT ON COLUMN {table}.{col} IS {_lit(text)}")
        except Exception as e:
            # 控制表可能由 DBA 预先创建；应用账号即使有读写权限也可能不是属主，
            # 此时 COMMENT 会报 42501。注释只是元数据增强，不能阻断目录读取/快照。
            if getattr(e, "pgcode", None) != "42501":
                raise


def scan(db: Db, schemas=("public",)) -> list[dict]:
    """实时扫描：表 + 字段。返回结构化的目录。"""
    if db.kind != "postgres":
        raise RuntimeError("数仓目录只支持 PostgreSQL")
    schemas = list(schemas)
    tables = db.rows(
        "select n.nspname as schema_name, c.relname as table_name, c.relkind, "
        "       c.reltuples::bigint as row_estimate, "
        "       pg_total_relation_size(c.oid) as total_bytes, "
        "       obj_description(c.oid,'pg_class') as table_comment "
        "from pg_class c join pg_namespace n on n.oid=c.relnamespace "
        "where n.nspname = any(?) and c.relkind in ('r','p','v','m') "
        "order by 1,2", (schemas,))
    cols = db.rows(
        "select table_schema, table_name, ordinal_position, column_name, data_type, "
        "       is_nullable, column_default, "
        "       col_description((quote_ident(table_schema)||'.'||quote_ident(table_name))::regclass::oid, "
        "                       ordinal_position) as col_comment "
        "from information_schema.columns "
        "where table_schema = any(?) "
        "order by table_schema, table_name, ordinal_position", (schemas,))

    by_table: dict[tuple, list] = {}
    for c in cols:
        by_table.setdefault((c["table_schema"], c["table_name"]), []).append({
            "ordinal": c["ordinal_position"],
            "name": c["column_name"],
            "type": c["data_type"],
            "nullable": c["is_nullable"],
            "default": c["column_default"],
            "comment": c["col_comment"],
        })

    out = []
    for t in tables:
        key = (t["schema_name"], t["table_name"])
        columns = by_table.get(key, [])
        commented = sum(1 for c in columns if c["comment"])
        out.append({
            "schema": t["schema_name"],
            "table": t["table_name"],
            "kind": KIND_MAP.get(t["relkind"], t["relkind"]),
            "row_estimate": t["row_estimate"] if (t["row_estimate"] or 0) >= 0 else None,
            "total_bytes": t["total_bytes"] or 0,
            "comment": t["table_comment"],
            "columns": columns,
            "column_count": len(columns),
            "commented_columns": commented,
        })
    return out


# ---------- 快照 ----------
def latest_snapshot(db: Db):
    return db.one("SELECT snap_id, taken_at FROM ctl_catalog_snapshot "
                  "ORDER BY taken_at DESC LIMIT 1")


def load_snapshot(db: Db, snap_id: str) -> dict:
    """返回 {(schema, table): {"columns": {col: type}, "comment": str}}"""
    tables = db.rows(
        "SELECT schema_name, table_name, table_comment FROM ctl_catalog_snapshot WHERE snap_id=?",
        (snap_id,))
    cols = db.rows(
        "SELECT schema_name, table_name, column_name, data_type FROM ctl_catalog_column "
        "WHERE snap_id=?", (snap_id,))
    out: dict = {}
    for t in tables:
        out[(t["schema_name"], t["table_name"])] = {
            "comment": t["table_comment"], "columns": {}}
    for c in cols:
        key = (c["schema_name"], c["table_name"])
        out.setdefault(key, {"comment": None, "columns": {}})["columns"][c["column_name"]] = c["data_type"]
    return out


def diff(prev: dict, cur: list[dict]) -> list[dict]:
    events = []
    cur_map = {(t["schema"], t["table"]): t for t in cur}
    for key in prev:
        if key not in cur_map:
            events.append({"schema": key[0], "table": key[1], "change": "TABLE_REMOVED",
                           "column": None, "old": None, "new": None})
    for key, t in cur_map.items():
        if key not in prev:
            events.append({"schema": key[0], "table": key[1], "change": "TABLE_ADDED",
                           "column": None, "old": None, "new": None})
            continue
        pc = prev[key]["columns"]
        cc = {c["name"]: c["type"] for c in t["columns"]}
        for name, typ in cc.items():
            if name not in pc:
                events.append({"schema": key[0], "table": key[1], "change": "COLUMN_ADDED",
                               "column": name, "old": None, "new": typ})
            elif pc[name] != typ:
                events.append({"schema": key[0], "table": key[1], "change": "TYPE_CHANGED",
                               "column": name, "old": pc[name], "new": typ})
        for name, typ in pc.items():
            if name not in cc:
                events.append({"schema": key[0], "table": key[1], "change": "COLUMN_REMOVED",
                               "column": name, "old": typ, "new": None})
    return events


def take_snapshot(db: Db, schemas=("public",)) -> dict:
    ensure_catalog(db)
    prev_row = latest_snapshot(db)
    prev = load_snapshot(db, prev_row["snap_id"]) if prev_row else {}
    tables = scan(db, schemas)
    snap_id = "S" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:4]
    db_name = db.scalar("SELECT current_database()")
    with db.transaction():
        for t in tables:
            db.execute(
                "INSERT INTO ctl_catalog_snapshot(snap_id, taken_at, db_name, schema_name, table_name, "
                "relkind, row_estimate, total_bytes, column_count, table_comment) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (snap_id, _utc(), db_name, t["schema"], t["table"], t["kind"],
                 t["row_estimate"], t["total_bytes"], t["column_count"], t["comment"]))
            for c in t["columns"]:
                db.execute(
                    "INSERT INTO ctl_catalog_column(snap_id, schema_name, table_name, ordinal, "
                    "column_name, data_type, is_nullable, col_default, col_comment) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (snap_id, t["schema"], t["table"], c["ordinal"], c["name"], c["type"],
                     c["nullable"], c["default"], c["comment"]))
    events = diff(prev, tables) if prev else []
    if events:
        with db.transaction():
            for e in events:
                db.execute(
                    "INSERT INTO ctl_schema_drift(drift_id, detected_at, snap_id, schema_name, table_name, "
                    "change_type, column_name, old_value, new_value) VALUES (?,?,?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex, _utc(), snap_id, e["schema"], e["table"],
                     e["change"], e["column"], e["old"], e["new"]))
    return {"snap_id": snap_id, "tables": len(tables), "drift": len(events),
            "first_snapshot": not bool(prev)}


def recent_drift(db: Db, limit: int = 20) -> list[dict]:
    return db.rows("SELECT * FROM ctl_schema_drift ORDER BY detected_at DESC LIMIT ?", (limit,))


def exact_row_count(db: Db, schema: str, table: str) -> int:
    return db.scalar(f'SELECT COUNT(*) FROM "{schema}"."{table}"') or 0


def indexes(db: Db, schema: str, table: str) -> list[dict]:
    return db.rows("SELECT indexname, indexdef FROM pg_indexes "
                   "WHERE schemaname=? AND tablename=? ORDER BY indexname", (schema, table))


def pretty_bytes(n: int) -> str:
    step = 1024.0
    v = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if v < step or unit == "TB":
            return f"{v:.0f} {unit}" if unit == "B" else f"{v:.1f} {unit}"
        v /= step
    return f"{v:.1f} TB"