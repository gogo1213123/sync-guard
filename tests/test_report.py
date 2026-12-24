"""v1.8.0 数据报表（syncguard.report + /api/v1/reports）测试。"""
from __future__ import annotations

import os
import shutil
import uuid
from contextlib import closing

import pytest
import yaml

from syncguard import report as rpt
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "report")


# ---------------- 夹具 / 工具 ----------------
@pytest.fixture()
def workdir():
    d = os.path.join(TMP, "case_" + uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _seed_db(dsn: str, n: int = 6) -> str:
    """在 pg 夹具的 sg_test schema 中建表：t_visit（汇总）+ t_visit_n（明细）。"""
    with closing(Db(dsn)) as db:
        db.execute("CREATE TABLE t_visit ("
                   "dept_code TEXT, visit_cnt INTEGER, amount_sum DOUBLE PRECISION)")
        db.execute("CREATE TABLE t_visit_n ("
                   "row_id INTEGER, dept_code TEXT, amount DOUBLE PRECISION)")
        visit_rows = [
            (f"D{i:02d}", 10 * (i + 1), 100.0 * (i + 1) + 0.5)
            for i in range(n)
        ]
        detail_rows = [
            (i, "D01" if i % 2 else "D02", float(i))
            for i in range(1, 11)
        ]
        with db.transaction():
            db.bulk_write("INSERT INTO t_visit (dept_code, visit_cnt, amount_sum)",
                          "", 3, visit_rows)
            db.bulk_write("INSERT INTO t_visit_n (row_id, dept_code, amount)",
                          "", 3, detail_rows)
    return dsn


def _write_yaml(reports_dir: str, filename: str, cfg: dict) -> str:
    os.makedirs(reports_dir, exist_ok=True)
    p = os.path.join(reports_dir, filename)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    return p


def _cfg(dsn: str, **over) -> dict:
    cfg = {
        "name": "dept_visit_report",
        "title": "科室就诊量 Top N",
        "description": "按科室汇总的就诊量",
        "source": {"dsn": dsn, "table": "t_visit"},
        "columns": ["dept_code", "visit_cnt", "amount_sum"],
        "order_by": "visit_cnt",
        "order": "desc",
        "limit": 2,
    }
    cfg.update(over)
    return cfg


# ---------------- syncguard.report ----------------
def test_run_report_columns_rows_order_limit(workdir, pg_dst_dsn):
    dsn = _seed_db(pg_dst_dsn)
    rdir = os.path.join(workdir, "reports")
    _write_yaml(rdir, "dept_visit_report.yaml", _cfg(dsn))

    out = rpt.run_report("dept_visit_report", rdir)
    assert out["name"] == "dept_visit_report"
    assert out["title"] == "科室就诊量 Top N"
    assert out["description"] == "按科室汇总的就诊量"
    assert out["columns"] == ["dept_code", "visit_cnt", "amount_sum"]
    assert len(out["rows"]) == 2                                   # 用 yaml limit=2
    assert [r["visit_cnt"] for r in out["rows"]] == [60, 50]       # desc
    assert [r["dept_code"] for r in out["rows"]] == ["D05", "D04"]
    assert set(out["rows"][0]) == {"dept_code", "visit_cnt", "amount_sum"}

    # asc 排序
    _write_yaml(rdir, "dept_asc.yaml", _cfg(dsn, name="dept_asc", order="asc", limit=3))
    out = rpt.run_report("dept_asc", rdir)
    assert [r["visit_cnt"] for r in out["rows"]] == [10, 20, 30]

    # 运行时 limit 覆盖 yaml
    out = rpt.run_report("dept_visit_report", rdir, limit=4)
    assert len(out["rows"]) == 4
    assert [r["visit_cnt"] for r in out["rows"]] == [60, 50, 40, 30]


def test_default_limit_50_and_hard_cap_200(workdir, pg_dst_dsn):
    dsn = _seed_db(pg_dst_dsn, n=230)
    rdir = os.path.join(workdir, "reports")
    cfg = _cfg(dsn)
    cfg.pop("limit")
    _write_yaml(rdir, "dept_visit_report.yaml", cfg)

    assert len(rpt.run_report("dept_visit_report", rdir)["rows"]) == 50               # 默认 50
    assert len(rpt.run_report("dept_visit_report", rdir, limit=999)["rows"]) == 200   # 硬上限 200

    # yaml 里写超上限也被夹到 200
    _write_yaml(rdir, "big.yaml", _cfg(dsn, name="big", limit=9999))
    assert len(rpt.run_report("big", rdir)["rows"]) == 200

    # limit <= 0 是错误，不是“全部”
    with pytest.raises(rpt.ReportError):
        rpt.run_report("dept_visit_report", rdir, limit=0)


def test_invalid_identifiers_raise_report_error(workdir, pg_dst_dsn):
    dsn = _seed_db(pg_dst_dsn)
    rdir = os.path.join(workdir, "reports")

    # 非法列名（带 SQL 注入）
    _write_yaml(rdir, "bad_col.yaml", _cfg(
        dsn, name="bad_col",
        columns=["dept_code", "visit_cnt; DROP TABLE t_visit"],
        order_by="dept_code"))
    with pytest.raises(rpt.ReportError):
        rpt.run_report("bad_col", rdir)

    # 非法表名
    _write_yaml(rdir, "bad_table.yaml", _cfg(
        dsn, name="bad_table",
        source={"dsn": dsn, "table": "t_visit; DROP TABLE t_visit"}))
    with pytest.raises(rpt.ReportError):
        rpt.run_report("bad_table", rdir)

    # 以数字开头的列名
    _write_yaml(rdir, "bad_col2.yaml", _cfg(
        dsn, name="bad_col2", columns=["dept_code", "1visit"], order_by="dept_code"))
    with pytest.raises(rpt.ReportError):
        rpt.run_report("bad_col2", rdir)

    # order_by 不在输出列里
    _write_yaml(rdir, "bad_order.yaml", _cfg(dsn, name="bad_order",
                                             order_by="not_in_columns"))
    with pytest.raises(rpt.ReportError):
        rpt.run_report("bad_order", rdir)

    # order 只能是 asc / desc
    _write_yaml(rdir, "bad_dir.yaml", _cfg(dsn, name="bad_dir", order="sideways"))
    with pytest.raises(rpt.ReportError):
        rpt.run_report("bad_dir", rdir)

    # 聚合函数白名单
    _write_yaml(rdir, "bad_fn.yaml", {
        "name": "bad_fn", "title": "x",
        "source": {"dsn": dsn, "table": "t_visit_n"},
        "group_by": ["dept_code"],
        "metrics": [{"name": "x", "fn": "exec", "column": "amount"}],
        "order_by": "dept_code", "order": "asc",
    })
    with pytest.raises(rpt.ReportError):
        rpt.run_report("bad_fn", rdir)

    # 注入尝试没有真的删表
    with closing(Db(dsn)) as db:
        n = db.scalar("SELECT COUNT(*) FROM t_visit")
    assert n == 6


def test_group_by_metrics_whitelist(workdir, pg_dst_dsn):
    dsn = _seed_db(pg_dst_dsn)
    rdir = os.path.join(workdir, "reports")
    _write_yaml(rdir, "dept_agg.yaml", {
        "name": "dept_agg",
        "title": "聚合报表",
        "source": {"dsn": dsn, "table": "t_visit_n"},
        "group_by": ["dept_code"],
        "metrics": [
            {"name": "rows_cnt", "fn": "count", "column": "*"},
            {"name": "amount_sum", "fn": "sum", "column": "amount"},
            {"name": "amount_avg", "fn": "avg", "column": "amount"},
            {"name": "amount_min", "fn": "min", "column": "amount"},
            {"name": "amount_max", "fn": "max", "column": "amount"},
        ],
        "order_by": "rows_cnt",
        "order": "desc",
        "limit": 10,
    })
    out = rpt.run_report("dept_agg", rdir)
    assert out["columns"] == ["dept_code", "rows_cnt", "amount_sum",
                              "amount_avg", "amount_min", "amount_max"]
    assert len(out["rows"]) == 2
    by = {r["dept_code"]: r for r in out["rows"]}
    # t_visit_n：i=1..10，奇数 → D01（1,3,5,7,9 = 25），偶数 → D02（2,4,6,8,10 = 30）
    assert by["D01"]["rows_cnt"] == 5 and by["D02"]["rows_cnt"] == 5
    assert float(by["D01"]["amount_sum"]) == pytest.approx(25.0)
    assert float(by["D02"]["amount_sum"]) == pytest.approx(30.0)
    assert float(by["D01"]["amount_avg"]) == pytest.approx(5.0)
    assert float(by["D01"]["amount_min"]) == pytest.approx(1.0)
    assert float(by["D02"]["amount_max"]) == pytest.approx(10.0)


def test_list_reports_sorted_and_skips_broken(workdir, pg_dst_dsn):
    dsn = _seed_db(pg_dst_dsn)
    rdir = os.path.join(workdir, "reports")
    _write_yaml(rdir, "b.yaml", _cfg(dsn, name="b_report", title="B", description="desc b"))
    _write_yaml(rdir, "a.yaml", _cfg(dsn, name="a_report", title="A", description="desc a"))
    _write_yaml(rdir, "broken.yaml", {"name": "broken",
                                      "source": {"dsn": dsn, "table": "t;drop"}})

    items = rpt.list_reports(rdir)
    assert [i["name"] for i in items] == ["a_report", "b_report"]
    assert items[0] == {"name": "a_report", "title": "A", "description": "desc a"}
    # 坏定义：清单里跳过；点名要它时给出具体错误而不是 404
    with pytest.raises(rpt.ReportError):
        rpt.run_report("broken", rdir)


def test_name_path_traversal_rejected(workdir, pg_dst_dsn):
    dsn = _seed_db(pg_dst_dsn)
    rdir = os.path.join(workdir, "reports")
    _write_yaml(rdir, "dept_visit_report.yaml", _cfg(dsn))
    for bad in ("../dept_visit_report", "..\\dept_visit_report", "a/b", "..", "", "a.b", "x y", "x\x00y"):
        with pytest.raises(rpt.ReportError):
            rpt.run_report(bad, rdir)


def test_unknown_report_raises_not_found(workdir):
    rdir = os.path.join(workdir, "reports")
    os.makedirs(rdir, exist_ok=True)
    with pytest.raises(rpt.ReportNotFound):
        rpt.run_report("nope", rdir)
    assert issubclass(rpt.ReportNotFound, rpt.ReportError)
    assert rpt.list_reports(os.path.join(workdir, "no_such_dir")) == []


# ---------------- /api/v1/reports ----------------
@pytest.fixture()
def api(workdir, monkeypatch, pg_dst_dsn):
    pytest.importorskip("fastapi.testclient")
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from webapp import api_reports
    from webapp.api_v1 import router as api_v1_router

    dsn = _seed_db(pg_dst_dsn)
    rdir = os.path.join(workdir, "reports")
    _write_yaml(rdir, "dept_visit_report.yaml", _cfg(dsn, name="dept_visit_report"))
    _write_yaml(rdir, "dept_asc.yaml", _cfg(dsn, name="dept_asc", title="升序报表",
                                            order="asc", limit=3))
    monkeypatch.setattr(api_reports, "REPORTS_DIR", rdir)

    home = os.path.join(workdir, "home")
    os.makedirs(home, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", home)

    # 共享文件 webapp/app.py 由监督者接线；这里自建应用挂上两个 router 做接口测试
    test_app = FastAPI()
    test_app.include_router(api_v1_router)
    test_app.include_router(api_reports.router)
    return TestClient(test_app, follow_redirects=False)


def _login(client, name="viewer1", pwd="secret123", role="viewer"):
    from syncguard import auth
    try:
        auth.create_user(name, pwd, role)
    except auth.AuthError:
        pass
    r = client.post("/api/v1/auth/login", json={"username": name, "password": pwd})
    assert r.status_code == 200, r.text
    return r


def test_api_requires_login(api):
    assert api.get("/api/v1/reports").status_code == 401
    assert api.get("/api/v1/reports/dept_visit_report").status_code == 401


def test_api_list_and_run_viewer_can_read(api):
    _login(api, "viewer1", "secret123", "viewer")

    r = api.get("/api/v1/reports")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    by = {i["name"]: i for i in items}
    assert {"dept_visit_report", "dept_asc"} <= set(by)
    assert by["dept_visit_report"] == {"name": "dept_visit_report",
                                       "title": "科室就诊量 Top N",
                                       "description": "按科室汇总的就诊量"}

    r = api.get("/api/v1/reports/dept_visit_report")
    assert r.status_code == 200, r.text
    rep = r.json()["report"]
    assert rep["name"] == "dept_visit_report"
    assert rep["columns"] == ["dept_code", "visit_cnt", "amount_sum"]
    assert len(rep["rows"]) == 2                      # yaml limit: 2
    assert [row["visit_cnt"] for row in rep["rows"]] == [60, 50]

    # limit 参数覆盖 yaml（asc 排序 + limit=3）
    r = api.get("/api/v1/reports/dept_asc", params={"limit": 3})
    assert r.status_code == 200, r.text
    assert [row["visit_cnt"] for row in r.json()["report"]["rows"]] == [10, 20, 30]

    # limit 超上限被夹到 200（表里只有 6 行 → 6 行）
    r = api.get("/api/v1/reports/dept_asc", params={"limit": 999})
    assert r.status_code == 200, r.text
    assert len(r.json()["report"]["rows"]) == 6


def test_api_unknown_report_404(api):
    _login(api)
    r = api.get("/api/v1/reports/no_such_report")
    assert r.status_code == 404, r.text
    assert "no_such_report" in r.json()["error"]


def test_api_traversal_and_bad_limit_rejected(api):
    _login(api)
    for bad in ("..%2Fsecret", "...", "a%2Fb", "a.b", "..%5Csecret"):
        r = api.get(f"/api/v1/reports/{bad}")
        assert r.status_code in (400, 404), (bad, r.status_code, r.text)

    r = api.get("/api/v1/reports/dept_visit_report", params={"limit": 0})
    assert r.status_code == 400, r.text

    # limit 不是整数：按文档约定走统一错误 JSON（400 + {error, detail}），不是 FastAPI 默认 422
    r = api.get("/api/v1/reports/dept_visit_report", params={"limit": "abc"})
    assert r.status_code == 400, r.text
    body = r.json()
    assert "error" in body
    assert "limit 必须是整数" in body["error"]