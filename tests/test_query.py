"""可视化查询（syncguard/query.py）测试：PostgreSQL 隔离 schema，不依赖外部服务。"""
import datetime as dt
import decimal
from contextlib import closing

import pytest

from syncguard import dialect as dg
from syncguard import query as qy
from syncguard.db import Db


@pytest.fixture()
def dsn(pg_src_dsn):
    """在 pg_src_dsn 指向的 sg_test schema 中建测试表（不碰 public）。"""
    with closing(Db(pg_src_dsn)) as db, db.transaction():
        db.execute(
            "CREATE TABLE t_patient ("
            "id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT)"
        )
        db.execute(
            "CREATE TABLE t_visit (vid TEXT PRIMARY KEY, amount DOUBLE PRECISION)"
        )
        db.executemany(
            "INSERT INTO t_patient(id, name, note) VALUES (?,?,?)",
            [(1, "张三", None), (2, "李四", "复诊"), (3, "王五", None)],
        )
    yield pg_src_dsn


@pytest.fixture()
def schema(pg_src_dsn):
    """当前连接实际生效的 schema（默认 sg_test，可通过环境变量覆盖）。"""
    with closing(Db(pg_src_dsn)) as db:
        return db.scalar("SELECT current_schema()")


def _table(schema: str, name: str) -> str:
    return f"{schema}.{name}"


def test_list_tables(dsn, schema):
    items = [t for t in qy.list_tables(dsn) if t["schema"] == schema]
    assert [t["display"] for t in items] == [
        _table(schema, "t_patient"),
        _table(schema, "t_visit"),
    ]
    assert all(t["kind"] == "table" for t in items)


def test_list_columns(dsn, schema):
    r = qy.list_columns(dsn, _table(schema, "t_patient"))
    assert r["table"] == _table(schema, "t_patient")
    assert [c["name"] for c in r["columns"]] == ["id", "name", "note"]
    assert r["columns"][1]["nullable"] == "NO"      # name TEXT NOT NULL


def test_select_all_fields_and_limit(dsn, schema):
    r = qy.select_rows(dsn, _table(schema, "t_patient"), limit=2)
    expected = {
        (1, "张三", None),
        (2, "李四", "复诊"),
        (3, "王五", None),
    }
    assert r["columns"] == ["id", "name", "note"]
    assert r["row_count"] == 2
    assert r["truncated"] is True
    assert len(r["rows"]) == 2
    # 查询没有 ORDER BY；LIMIT 只保证返回任意 2 行，不假设物理顺序。
    assert all(tuple(row) in expected for row in r["rows"])
    assert r["elapsed_ms"] >= 0


def test_select_subset_fields_keeps_order(dsn, schema):
    r = qy.select_rows(dsn, _table(schema, "t_patient"),
                       fields=["note", "id"], limit=10)
    assert r["columns"] == ["note", "id"]
    assert r["truncated"] is False
    assert r["row_count"] == 3
    rows = sorted(r["rows"], key=lambda row: row[1])
    assert rows == [[None, 1], ["复诊", 2], [None, 3]]


def test_unknown_table(dsn, schema):
    with pytest.raises(qy.QueryError) as e:
        qy.select_rows(dsn, _table(schema, "nope"))
    assert e.value.status == 404


def test_unknown_field(dsn, schema):
    with pytest.raises(qy.QueryError) as e:
        qy.select_rows(dsn, _table(schema, "t_patient"), fields=["id", "nope"])
    assert "字段不存在" in str(e.value)


def test_injection_is_rejected(dsn, schema):
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, f"{_table(schema, 't_patient')}; DROP TABLE t_visit")
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, _table(schema, "t_patient"),
                       fields=['id" , "note'])
    # 表还在
    assert qy.select_rows(dsn, _table(schema, "t_visit"))["row_count"] == 0


def test_limit_is_clamped(dsn, schema):
    table = _table(schema, "t_patient")
    assert qy.select_rows(dsn, table, limit=999999)["limit"] == qy.MAX_LIMIT
    assert qy.select_rows(dsn, table, limit=0)["limit"] == 1



def test_query_connection_is_readonly(dsn):
    """查询连接必须是只读会话：即使拿到连接也不能写。"""
    with qy._open(dsn) as (kind, conn):
        assert kind == "postgres"
        with pytest.raises(Exception) as e:
            conn.cursor().execute("CREATE TABLE should_not_exist (id INTEGER)")
    assert getattr(e.value, "pgcode", None) == "25006" or "read-only" in str(e.value).lower()


def test_jsonable():
    assert qy._jsonable(None) is None
    assert qy._jsonable(dt.datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02T03:04:05"
    assert qy._jsonable(dt.date(2026, 1, 2)) == "2026-01-02"
    assert qy._jsonable(decimal.Decimal("12.30")) == "12.30"
    assert qy._jsonable(b"\x00\x01") == "<binary 2 bytes>"


def test_decode_gbk_connect_error():
    """Windows 中文版 PG 的报错是 GBK，psycopg2 会抛 UnicodeDecodeError；要还原成人话。"""
    raw = 'connection failed: 致命错误: 用户 "syncguard" Password 认证失败'.encode("gbk")
    with pytest.raises(UnicodeDecodeError) as e:
        raw.decode("utf-8")
    text = dg.decode_driver_error(e.value)
    assert text and "认证失败" in text
    assert dg.decode_driver_error(ValueError("x")) is None


def test_pg_connect_error_is_readable(monkeypatch):
    """连接失败（含密码错误）要给出可读文本，而不是 UnicodeDecodeError。"""
    psycopg2 = pytest.importorskip("psycopg2")
    raw = '致命错误: 用户 "syncguard" Password 认证失败'.encode("gbk")

    def boom(*a, **k):
        raw.decode("utf-8")          # 必然抛 UnicodeDecodeError，与真机一致

    monkeypatch.setattr(psycopg2, "connect", boom)
    with pytest.raises(qy.QueryError) as e:
        qy.list_tables("postgresql://syncguard@127.0.0.1:5432/syncguard_src")
    assert "认证失败" in str(e.value)
    assert "0xd6" not in str(e.value)
    assert e.value.status == 502


def test_filter_equals(dsn, schema):
    r = qy.select_rows(dsn, _table(schema, "t_patient"),
                       filters=[{"field": "id", "op": "=", "value": "2"}])
    assert r["row_count"] == 1
    assert r["rows"][0] == [2, "李四", "复诊"]


def test_filter_contains_and_compare(dsn, schema):
    table = _table(schema, "t_patient")
    r = qy.select_rows(dsn, table, fields=["name"],
                       filters=[{"field": "name", "op": "contains", "value": "张"}])
    assert r["rows"] == [["张三"]]
    r2 = qy.select_rows(dsn, table, fields=["id"],
                        filters=[{"field": "id", "op": ">=", "value": "2"}])
    assert sorted(row[0] for row in r2["rows"]) == [2, 3]


def test_filter_null_and_multi(dsn, schema):
    table = _table(schema, "t_patient")
    r = qy.select_rows(dsn, table, fields=["id"],
                       filters=[{"field": "note", "op": "is_null"}])
    assert sorted(row[0] for row in r["rows"]) == [1, 3]
    r2 = qy.select_rows(dsn, table, fields=["id"], filters=[
        {"field": "id", "op": ">", "value": "1"},
        {"field": "note", "op": "not_null"},
    ])
    assert [row[0] for row in r2["rows"]] == [2]


def test_filter_values_are_parameterized(dsn, schema):
    """值不拼进 SQL：注入文本只会当普通字符串；字段/运算符走白名单。"""
    table = _table(schema, "t_patient")
    r = qy.select_rows(dsn, table, fields=["id"],
                       filters=[{"field": "name", "op": "=", "value": "' OR 1=1 --"}])
    assert r["row_count"] == 0
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, table,
                       filters=[{"field": "nope", "op": "=", "value": "x"}])
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, table,
                       filters=[{"field": "id", "op": "drop", "value": "1"}])


def test_filter_requires_value(dsn, schema):
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, _table(schema, "t_patient"),
                       filters=[{"field": "id", "op": "=", "value": ""}])


def test_filter_contains_on_numeric_column(dsn, schema):
    """数值列用「包含」也要能查（PG 下先 CAST 成 TEXT，再 LIKE）。"""
    r = qy.select_rows(dsn, _table(schema, "t_patient"), fields=["id"],
                       filters=[{"field": "id", "op": "contains", "value": "1"}])
    assert [row[0] for row in r["rows"]] == [1]


def test_resolve_table_reports_no_select_privilege(monkeypatch):
    """表存在但当前账号没有 SELECT 权限 → 403 明确提示（不能 200 返 0 列、显示「没有读到字段」）。"""
    from syncguard import query as qy

    readable = [{"schema": "public", "name": "src_visit_diag", "kind": "table",
                 "display": "public.src_visit_diag"}]
    hidden = readable + [{"schema": "public", "name": "secret_tbl", "kind": "table",
                          "display": "public.secret_tbl"}]

    def fake_table_rows(kind, conn, with_privilege=True):
        return readable if with_privilege else hidden

    monkeypatch.setattr(qy, "_table_rows", fake_table_rows)
    with pytest.raises(qy.QueryError) as e:
        qy._resolve_table("postgres", object(), "public.secret_tbl")
    assert e.value.status == 403
    assert "没有 SELECT 权限" in str(e.value) and "public.secret_tbl" in str(e.value)

    with pytest.raises(qy.QueryError) as e2:
        qy._resolve_table("postgres", object(), "public.no_such_table")
    assert e2.value.status == 404
