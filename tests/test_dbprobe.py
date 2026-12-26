"""连库先探 + 自适应 DDL（syncguard/dbprobe.py）。

两类用例：
  1. 假连接（不连库）：判定逻辑 —— 已存在就跳过（不撞 42501）、缺对象没权限要给出
     「属主是谁 / 让谁跑哪条 SQL」；
  2. 真 PostgreSQL（sg_test 隔离 schema）：relation() / apply_ddl() 的 SQL 在真库上跑得通。
"""
from contextlib import closing

import pytest

from syncguard import dbprobe
from syncguard.db import Db


class _Denied(Exception):
    """假装 psycopg2 的 InsufficientPrivilege：pgcode=42501。"""
    pgcode = "42501"


class _FakeDb:
    """只回放 dbprobe 用到的 3 个方法：one / scalar / execute。"""

    def __init__(self, relations=None, user="syncguard", deny=()):
        self.relations = relations or {}
        self.user = user
        self.deny = tuple(deny)
        self.executed = []

    def one(self, sql, params=()):
        return self.relations.get(params[0] if params else "")

    def scalar(self, sql, params=()):
        return self.user if "current_user" in sql else None

    def execute(self, sql, params=()):
        if any(k in sql for k in self.deny):
            raise _Denied("错误: 必须是表 t 的属主")
        self.executed.append(sql)


def test_apply_ddl_skips_existing_table_and_index():
    """表 / 索引已存在 → 直接跳过，一条 SQL 都不执行（PG 建索引即使已存在也会查属主）。"""
    db = _FakeDb(relations={
        "t": {"owner": "codex", "is_owner": False},
        "ux_t_bk": {"owner": "codex", "is_owner": False},
    })
    res = dbprobe.apply_ddl(db, [
        "CREATE TABLE IF NOT EXISTS t (id TEXT)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_t_bk ON t(id)",
    ])
    assert [r["status"] for r in res] == ["exists", "exists"]
    assert db.executed == []
    assert dbprobe.denied(res) == []


def test_apply_ddl_missing_index_without_owner_explains_how_to_fix():
    """缺索引 + 不是属主 → denied（不抛 42501），提示里要有属主名和该跑的 SQL。"""
    db = _FakeDb(relations={"t": {"owner": "codex", "is_owner": False}},
                 deny=("CREATE UNIQUE INDEX",))
    res = dbprobe.apply_ddl(db, ["CREATE UNIQUE INDEX IF NOT EXISTS ux_t_bk ON t(id)"])
    assert res[0]["status"] == "denied"
    msg = res[0]["message"]
    assert "ux_t_bk" in msg and "codex" in msg
    assert "ALTER TABLE t OWNER TO syncguard" in msg
    with pytest.raises(dbprobe.DdlPermissionError) as ei:
        dbprobe.raise_if_denied(res)
    assert "ux_t_bk" in str(ei.value)


def test_apply_ddl_creates_missing_objects():
    db = _FakeDb()
    res = dbprobe.apply_ddl(db, [
        "CREATE TABLE IF NOT EXISTS t (id TEXT)",
        "CREATE INDEX IF NOT EXISTS ix_t_id ON t(id)",
    ])
    assert [r["status"] for r in res] == ["created", "created"]
    assert len(db.executed) == 2


def test_require_owner_blocks_non_owner_only():
    db = _FakeDb(relations={"t": {"owner": "codex", "is_owner": False}})
    with pytest.raises(dbprobe.DdlPermissionError):
        dbprobe.require_owner(db, "t", "DROP")
    ok = _FakeDb(relations={"t": {"owner": "syncguard", "is_owner": True}})
    dbprobe.require_owner(ok, "t", "DROP")        # 属主 → 放行
    dbprobe.require_owner(_FakeDb(), "t", "DROP")  # 表不存在 → IF EXISTS 语义，放行


def test_apply_ddl_real_pg_is_idempotent(pg_dst_dsn):
    """真库：第一次建（created），第二次全 exists（跳过）；relation() 能报出属主 = 当前账号。"""
    with closing(Db(pg_dst_dsn)) as db:
        stmts = [
            "CREATE TABLE IF NOT EXISTS t_probe (id TEXT)",
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_t_probe_bk ON t_probe(id)",
        ]
        r1 = dbprobe.apply_ddl(db, stmts)
        assert [r["status"] for r in r1] == ["created", "created"]
        r2 = dbprobe.apply_ddl(db, stmts)
        assert [r["status"] for r in r2] == ["exists", "exists"]

        info = dbprobe.relation(db, "t_probe")
        assert info and info["is_owner"] and info["owner"] == "syncguard"
        assert dbprobe.can(db, "t_probe", "SELECT") is True
        assert dbprobe.table_privileges(db, "t_probe")["select"] is True
        assert dbprobe.relation(db, "no_such_table_xyz") is None
        assert dbprobe.can(db, "no_such_table_xyz", "SELECT") is False
        assert dbprobe.can_create_in_schema(db, "t_probe") is True
        env = dbprobe.env_summary(db)
        assert env["current_user"] == "syncguard" and env["schema"] == "sg_test"
