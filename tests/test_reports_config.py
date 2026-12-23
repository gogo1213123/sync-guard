"""仓库内置报表配置（reports/*.yaml）测试。

v1.10.0 去 SQLite 后内置报表统一指向 PostgreSQL 目标库：这里只做离线校验
（load_report / build_sql / list_reports），不连接真实 PG。
"""
from __future__ import annotations

import os

import pytest

from syncguard import report as rpt

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS_DIR = os.path.join(PROJECT, "reports")
PG_DSN = "postgresql://syncguard@127.0.0.1:5432/syncguard_dst"


def _yaml_files():
    return [os.path.join(REPORTS_DIR, fn) for fn in sorted(os.listdir(REPORTS_DIR))
            if fn.lower().endswith((".yaml", ".yml"))]


def test_reports_dir_has_builtin_reports():
    files = _yaml_files()
    assert files, f"reports/ 下没有报表定义：{REPORTS_DIR}"
    names = {rpt.load_report(p).name for p in files}
    assert {"dept_visit_report", "dept_lab_report"} <= names


@pytest.mark.parametrize("path", _yaml_files(), ids=os.path.basename)
def test_builtin_report_uses_postgres_dsn(path):
    fn = os.path.basename(path)
    d = rpt.load_report(path)
    assert d.source_dsn.startswith("postgresql://"), f"{fn} 数据源不是 PostgreSQL：{d.source_dsn}"
    assert "data/target.db" not in d.source_dsn, f"{fn} 仍指向已删除的 data/target.db"
    assert d.source_dsn == PG_DSN
    assert d.source_table and d.columns
    # 拼 SQL 是纯离线操作，不会连接真实 PG
    sql = rpt.build_sql(d)
    assert d.source_table in sql and "LIMIT" in sql


def test_builtin_report_files_have_no_sqlite_or_legacy_db_reference():
    for path in _yaml_files():
        fn = os.path.basename(path)
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        assert "data/target.db" not in text, f"{fn} 的配置或注释仍在引用 data/target.db"
        assert "sqlite:///" not in text, f"{fn} 仍在引用 sqlite"
        assert "postgresql://" in text, f"{fn} 没有 PostgreSQL DSN"


def test_list_reports_offline_returns_builtin_reports():
    items = rpt.list_reports(REPORTS_DIR)
    names = {i["name"] for i in items}
    assert {"dept_visit_report", "dept_lab_report"} <= names
    for i in items:
        assert i["title"]
