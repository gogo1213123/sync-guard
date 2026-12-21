"""可视化查询（syncguard/query.py）测试：自建 SQLite，不依赖外部服务。"""
import datetime as dt
import decimal
import os
import shutil
import sqlite3
import uuid

import pytest

from syncguard import query as qy

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "query")


@pytest.fixture()
def dsn():
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "demo.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t_patient (id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT)")
    conn.execute("CREATE TABLE t_visit (vid TEXT PRIMARY KEY, amount REAL)")
    conn.executemany("INSERT INTO t_patient(id, name, note) VALUES (?,?,?)",
                     [(1, "张三", None), (2, "李四", "复诊"), (3, "王五", None)])
    conn.commit()
    conn.close()
    yield f"sqlite:///{path}"
    shutil.rmtree(d, ignore_errors=True)


def test_list_tables(dsn):
    items = qy.list_tables(dsn)
    assert [t["display"] for t in items] == ["t_patient", "t_visit"]
    assert all(t["kind"] == "table" for t in items)


def test_list_columns(dsn):
    r = qy.list_columns(dsn, "t_patient")
    assert r["table"] == "t_patient"
    assert [c["name"] for c in r["columns"]] == ["id", "name", "note"]
    assert r["columns"][1]["nullable"] == "NO"      # name TEXT NOT NULL


def test_select_all_fields_and_limit(dsn):
    r = qy.select_rows(dsn, "t_patient", limit=2)
    assert r["columns"] == ["id", "name", "note"]
    assert r["row_count"] == 2
    assert r["truncated"] is True
    assert r["rows"][0] == [1, "张三", None]
    assert r["elapsed_ms"] >= 0


def test_select_subset_fields_keeps_order(dsn):
    r = qy.select_rows(dsn, "t_patient", fields=["note", "id"], limit=10)
    assert r["columns"] == ["note", "id"]
    assert r["truncated"] is False
    assert r["row_count"] == 3
    assert r["rows"][0] == [None, 1]


def test_unknown_table(dsn):
    with pytest.raises(qy.QueryError) as e:
        qy.select_rows(dsn, "nope")
    assert e.value.status == 404


def test_unknown_field(dsn):
    with pytest.raises(qy.QueryError) as e:
        qy.select_rows(dsn, "t_patient", fields=["id", "nope"])
    assert "字段不存在" in str(e.value)


def test_injection_is_rejected(dsn):
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, "t_patient; DROP TABLE t_visit")
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, "t_patient", fields=['id" , "note'])
    # 表还在
    assert qy.select_rows(dsn, "t_visit")["row_count"] == 0


def test_limit_is_clamped(dsn):
    assert qy.select_rows(dsn, "t_patient", limit=999999)["limit"] == qy.MAX_LIMIT
    assert qy.select_rows(dsn, "t_patient", limit=0)["limit"] == 1


def test_missing_sqlite_file_is_not_created():
    p = os.path.join(TMP, "no_such_" + uuid.uuid4().hex[:6] + ".db")
    with pytest.raises(qy.QueryError):
        qy.list_tables(f"sqlite:///{p}")
    assert not os.path.exists(p)


def test_jsonable():
    assert qy._jsonable(None) is None
    assert qy._jsonable(dt.datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02T03:04:05"
    assert qy._jsonable(dt.date(2026, 1, 2)) == "2026-01-02"
    assert qy._jsonable(decimal.Decimal("12.30")) == "12.30"
    assert qy._jsonable(b"\x00\x01") == "<binary 2 bytes>"



def test_decode_gbk_connect_error():
    """Windows 中文版 PG 的报错是 GBK，psycopg2 会抛 UnicodeDecodeError；要还原成人话。"""
    from syncguard import dialect as dg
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

def test_filter_equals(dsn):
    r = qy.select_rows(dsn, "t_patient", filters=[{"field": "id", "op": "=", "value": "2"}])
    assert r["row_count"] == 1
    assert r["rows"][0] == [2, "李四", "复诊"]


def test_filter_contains_and_compare(dsn):
    r = qy.select_rows(dsn, "t_patient", fields=["name"],
                       filters=[{"field": "name", "op": "contains", "value": "张"}])
    assert r["rows"] == [["张三"]]
    r2 = qy.select_rows(dsn, "t_patient", fields=["id"],
                        filters=[{"field": "id", "op": ">=", "value": "2"}])
    assert [row[0] for row in r2["rows"]] == [2, 3]


def test_filter_null_and_multi(dsn):
    r = qy.select_rows(dsn, "t_patient", fields=["id"],
                       filters=[{"field": "note", "op": "is_null"}])
    assert [row[0] for row in r["rows"]] == [1, 3]
    r2 = qy.select_rows(dsn, "t_patient", fields=["id"], filters=[
        {"field": "id", "op": ">", "value": "1"},
        {"field": "note", "op": "not_null"},
    ])
    assert [row[0] for row in r2["rows"]] == [2]


def test_filter_values_are_parameterized(dsn):
    """值不拼进 SQL：注入文本只会当普通字符串；字段/运算符走白名单。"""
    r = qy.select_rows(dsn, "t_patient", fields=["id"],
                       filters=[{"field": "name", "op": "=", "value": "' OR 1=1 --"}])
    assert r["row_count"] == 0
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, "t_patient", filters=[{"field": "nope", "op": "=", "value": "x"}])
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, "t_patient", filters=[{"field": "id", "op": "drop", "value": "1"}])


def test_filter_requires_value(dsn):
    with pytest.raises(qy.QueryError):
        qy.select_rows(dsn, "t_patient", filters=[{"field": "id", "op": "=", "value": ""}])

def test_filter_contains_on_numeric_column(dsn):
    """数值列用「包含」也要能查（SQLite 下同样走 CAST AS TEXT）。"""
    r = qy.select_rows(dsn, "t_patient", fields=["id"],
                       filters=[{"field": "id", "op": "contains", "value": "1"}])
    assert [row[0] for row in r["rows"]] == [1]
