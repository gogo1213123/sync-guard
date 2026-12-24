"""SQL 方言判定测试（PostgreSQL / MySQL）。"""
import importlib.util
import os

import pytest

from syncguard import dialect as dg


def test_detect_by_scheme():
    assert dg.detect("postgresql://u:p@h:5432/db").name == "postgres"
    assert dg.detect("postgres://u:p@h/db").name == "postgres"
    assert dg.detect("mysql://u:p@h:3306/db").name == "mysql"
    assert dg.detect("mariadb://u:p@h/db").name == "mysql"      # MariaDB 走 MySQL 方言



def test_detect_unknown_scheme_raises():
    with pytest.raises(dg.DialectError) as e:
        dg.detect("oracle://u:p@h:1521/db")
    assert "oracle" in str(e.value)


def test_detect_empty_scheme_raises():
    with pytest.raises(dg.DialectError):
        dg.detect("D:/tmp/x.db")


def test_capabilities_are_not_interchangeable():
    pg, my = dg.BY_NAME["postgres"], dg.BY_NAME["mysql"]
    # PG 的 upsert 用 excluded，MySQL 没有这个关键字
    assert pg.supports("on_conflict") and pg.supports("excluded_inserted")
    assert my.supports("on_duplicate_key") and not my.supports("on_conflict")
    assert not my.supports("excluded_inserted")
    # 服务端游标只有 PG/MySQL 有
    assert pg.supports("named_cursor") and my.supports("server_side_cursor")
    # 注释能力只有 PG/MySQL 有
    assert pg.supports("comment_on") and my.supports("table_comment")
    assert set(dg.BY_NAME) == {"postgres", "mysql"}


def test_mask_dsn_hides_password():
    assert dg.mask_dsn("postgresql://syncguard:secret@127.0.0.1:5432/db") == \
        "postgresql://syncguard:***@127.0.0.1:5432/db"
    assert dg.mask_dsn("mysql://root:p%40ss@h/db") == "mysql://root:***@h/db"
    # 没有密码的 DSN 原样返回
    assert dg.mask_dsn("postgresql://syncguard@127.0.0.1:5432/db") == \
        "postgresql://syncguard@127.0.0.1:5432/db"


def test_family_of():
    assert dg.family_of("PostgreSQL 18.4 on x86_64") == "postgres"
    assert dg.family_of("9.2.0") is None
    assert dg.family_of("11.4.2-MariaDB") == "mariadb"
    assert dg.family_of("8.0.36") is None


def test_probe_mysql_reports_missing_driver():
    if importlib.util.find_spec("pymysql") is not None:
        pytest.skip("已安装 pymysql，跳过缺驱动用例")
    with pytest.raises(dg.DialectError) as e:
        dg.probe("mysql://u:p@127.0.0.1:3306/db")
    assert "pymysql" in str(e.value)


def test_probe_postgres_against_local():
    dsn = os.environ.get("SYNCGUARD_PG_SRC")
    if not dsn:
        pytest.skip("未设置 SYNCGUARD_PG_SRC")
    info = dg.probe(dsn)
    assert info["declared"] == "postgres"
    assert info["match"] is True
    assert "postgres" in info["server_version"].lower()


def test_probe_postgres_connect_error_decoded(monkeypatch):
    """probe 也走同一套解码：错密码不能再抛 UnicodeDecodeError。"""
    psycopg2 = pytest.importorskip("psycopg2")
    raw = '致命错误: Password 认证失败'.encode("gbk")

    def boom(*a, **k):
        raw.decode("utf-8")

    monkeypatch.setattr(psycopg2, "connect", boom)
    with pytest.raises(dg.DialectError) as e:
        dg.probe("postgresql://u@127.0.0.1:5432/x")
    assert "认证失败" in str(e.value)