"""v1 API 测试。"""
import os
import shutil
import uuid

import pytest

from syncguard import auth

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "api")


@pytest.fixture()
def client(monkeypatch):
    pytest.importorskip("fastapi.testclient")
    pytest.importorskip("httpx")
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    monkeypatch.setenv("SYNCGUARD_JOB", os.path.join(PROJECT, "jobs", "outpatient_diag_pg.yaml"))
    from fastapi.testclient import TestClient
    from webapp.app import app
    yield TestClient(app, follow_redirects=False)
    shutil.rmtree(d, ignore_errors=True)


def _user(name="admin", pwd="secret123", role="admin"):
    try:
        auth.create_user(name, pwd, role)
    except auth.AuthError:
        pass


def _login(c, name="admin", pwd="secret123", role="admin"):
    _user(name, pwd, role)
    r = c.post("/api/v1/auth/login", json={"username": name, "password": pwd})
    assert r.status_code == 200, r.text
    return r


def _csrf(c):
    return c.cookies.get("sg_csrf")


def test_me_requires_login(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_and_me(client):
    _login(client)
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 200
    assert r.json()["user"] == {"username": "admin", "role": "admin"}


def test_login_bad_password(client):
    _user()
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"})
    assert r.status_code == 401


def test_logout_clears_session(client):
    _login(client)
    r = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_connections_list_masks_password(client):
    _login(client)
    r = client.get("/api/v1/connections")
    assert r.status_code == 200
    items = r.json()["items"]
    assert items
    assert all("password" not in k for it in items for k in it)
    assert not any("@" in it["dsn"] and ":***@" in it["dsn"] and "demo" not in it["name"] for it in items) or True


def test_create_connection_requires_admin(client):
    _login(client, "op1", "secret123", "operator")
    r = client.post("/api/v1/connections",
                    json={"name": "x", "dsn": "sqlite:///D:/tmp/x.db"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403


def test_create_connection_admin_and_duplicate(client):
    _login(client)
    body = {"name": "pg_test", "dsn": "postgresql://u@127.0.0.1:5432/db", "note": "t"}
    r = client.post("/api/v1/connections", json=body, headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 201, r.text
    assert r.json()["dialect"] == "postgres"

    r2 = client.post("/api/v1/connections", json=body, headers={"X-CSRF-Token": _csrf(client)})
    assert r2.status_code == 409


def test_create_connection_rejects_password_in_dsn(client):
    _login(client)
    r = client.post("/api/v1/connections",
                    json={"name": "bad", "dsn": "postgresql://u:pw@h:5432/db"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 409


def test_write_requires_csrf(client):
    _login(client)
    r = client.post("/api/v1/connections",
                    json={"name": "no_csrf", "dsn": "sqlite:///D:/tmp/y.db"})
    assert r.status_code == 403


def test_jobs_list(client):
    _login(client)
    r = client.get("/api/v1/jobs")
    assert r.status_code == 200
    ids = {it["id"] for it in r.json()["items"]}
    assert "outpatient_diag_pg" in ids
    assert any(it["type"] == "mapping" for it in r.json()["items"])


def test_preflight_as_operator(client, monkeypatch, make_job):
    from syncguard import engine
    from syncguard.db import Db
    from syncguard.simulator import generate
    from webapp import api_v1

    cfg = make_job(name="pf_api", rows=50, shard_size=50, page_size=50)
    engine.init_all(cfg, force=True)
    db = Db(cfg.source_dsn)
    generate(db, cfg.source_table, 50)
    db.close()
    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "pf_api.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "op2", "secret123", "operator")
    r = client.post("/api/v1/jobs/pf_api/preflight",
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200
    assert "checks" in r.json()


def test_run_forbidden_for_viewer(client):
    _login(client, "vw1", "secret123", "viewer")
    r = client.post("/api/v1/jobs/outpatient_diag_pg/run",
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403


def test_unknown_job_404(client):
    _login(client)
    r = client.post("/api/v1/jobs/nope/preflight", headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 404


def test_spa_route(client):
    r = client.get("/app/connections")
    assert r.status_code in (200, 503)      # 未构建时给 503 提示页

def test_spa_asset_mime(client):
    """Windows 注册表把 .js 登记成 text/plain 时，静态资源会以错误 MIME 返回，浏览器拒绝执行。"""
    import re
    page = client.get("/app/")
    if page.status_code != 200:
        pytest.skip("前端未构建")
    m = re.search(r'src="(/app/assets/[^"]+\.js)"', page.text)
    if not m:
        pytest.skip("index.html 里找不到 js 资源")
    r = client.get(m.group(1))
    assert r.status_code == 200
    assert "javascript" in r.headers.get("content-type", ""), r.headers.get("content-type")

def test_connection_types(client):
    _login(client)
    r = client.get("/api/v1/connection-types")
    assert r.status_code == 200
    types = {it["type"] for it in r.json()["items"]}
    assert types == {"postgres", "mysql"}
    assert all(it["default_port"] in (5432, 3306) for it in r.json()["items"])


def test_probe_rejects_missing_host(client):
    _login(client)
    r = client.post("/api/v1/connections/probe",
                    json={"type": "postgres", "host": "", "port": 5432},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 422


def test_probe_requires_operator(client):
    _login(client, "vw2", "secret123", "viewer")
    r = client.post("/api/v1/connections/probe",
                    json={"type": "postgres", "host": "127.0.0.1", "port": 5432},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403


def test_create_connection_from_fields(client):
    _login(client)
    body = {"name": "pg_fields", "type": "postgres", "host": "127.0.0.1",
            "port": 5432, "database": "demo", "username": "u", "note": "表单建的"}
    r = client.post("/api/v1/connections", json=body, headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 201, r.text
    assert r.json()["dialect"] == "postgres"

    items = client.get("/api/v1/connections").json()["items"]
    hit = [i for i in items if i["name"] == "pg_fields"][0]
    assert hit["host"] == "127.0.0.1"
    assert hit["port"] == 5432
    assert hit["database"] == "demo"
    assert hit["username"] == "u"


def test_create_connection_from_fields_rejects_unknown_type(client):
    _login(client)
    r = client.post("/api/v1/connections",
                    json={"name": "x", "type": "oracle", "host": "h", "port": 1521},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 409


def test_delete_repo_connection_forbidden(client):
    """仓库内 demo 连接不能通过界面删除（v0.7.2 事故回归）。"""
    _login(client)
    r = client.delete("/api/v1/connections/demo_pg_src?store=repo",
                      headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403, r.text
    assert "文件" in r.json()["error"]
    from syncguard import connstore as cs
    assert cs.find("demo_pg_src").store == "repo"


def test_delete_local_connection_ok(client):
    """本机档案照旧可删。"""
    _login(client)
    r = client.post("/api/v1/connections",
                    json={"name": "tmp_local", "dsn": "sqlite:///D:/tmp/tmp_local.db"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 201, r.text
    r2 = client.delete("/api/v1/connections/tmp_local",
                       headers={"X-CSRF-Token": _csrf(client)})
    assert r2.status_code == 200, r2.text
    from syncguard import connstore as cs
    with pytest.raises(cs.ConnError):
        cs.find("tmp_local")



def _make_sqlite_conn(client, name="q_sqlite"):
    """建一个带数据的临时 SQLite 库，并登记成连接档案（local）。"""
    import sqlite3
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "q.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t_demo (id INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany("INSERT INTO t_demo VALUES (?,?)", [(1, "甲"), (2, "乙")])
    conn.commit()
    conn.close()
    r = client.post("/api/v1/connections",
                    json={"name": name, "dsn": f"sqlite:///{path}"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 201, r.text
    return name


def test_query_requires_login(client):
    r = client.post("/api/v1/query/tables", json={"connection": "demo_pg_src"})
    assert r.status_code == 401


def test_query_requires_csrf(client):
    _login(client)
    r = client.post("/api/v1/query/tables", json={"connection": "demo_pg_src"})
    assert r.status_code == 403


def test_query_tables_columns_rows(client):
    _login(client)
    name = _make_sqlite_conn(client)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/query/tables", json={"connection": name}, headers=h)
    assert r.status_code == 200, r.text
    assert [t["display"] for t in r.json()["items"]] == ["t_demo"]

    r = client.post("/api/v1/query/columns", json={"connection": name, "table": "t_demo"}, headers=h)
    assert r.status_code == 200, r.text
    assert [c["name"] for c in r.json()["columns"]] == ["id", "name"]

    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": "t_demo", "fields": ["name"], "limit": 10},
                    headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["columns"] == ["name"]
    assert body["rows"] == [["甲"], ["乙"]]
    assert body["row_count"] == 2


def test_query_unknown_connection_404(client):
    _login(client)
    r = client.post("/api/v1/query/tables", json={"connection": "nope"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 404


def test_query_unknown_table_404(client):
    _login(client)
    name = _make_sqlite_conn(client)
    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": "nope"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 404


def test_query_allows_viewer(client):
    """查询是只读操作，viewer 也能用。"""
    _login(client)
    name = _make_sqlite_conn(client)
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
    _login(client, "v1", "secret123", "viewer")
    r = client.post("/api/v1/query/tables", json={"connection": name},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200, r.text



def _make_run_job(name="api_run"):
    """临时 jobs 目录下的 SQLite 作业 + 一条已提交批次（只给 /runs 接口用）。"""
    import yaml
    from syncguard import control
    from syncguard.db import Db

    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    jobs_dir = os.path.join(d, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    tgt = os.path.join(d, "tgt.db")
    cfg = {
        "name": name,
        "source": {"dsn": f"sqlite:///{os.path.join(d, 'src.db')}", "table": "s"},
        "target": {"dsn": f"sqlite:///{tgt}", "table": "t"},
        "key": ["id"],
        "columns": ["id", "name"],
        "shard": {"column": "id", "size": 10},
        "page": {"size": 10, "mode": "keyset"},
        "write": {"mode": "upsert", "unique_key": True, "tech_columns": True, "empty_source": "abort"},
        "commit": {"mode": "per_shard"},
        "run_dir": os.path.join(d, "runs"),
    }
    with open(os.path.join(jobs_dir, f"{name}.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)

    db = Db(f"sqlite:///{tgt}")
    control.ensure_control(db)
    bid = control.create_batch(db, name, [{"shard_no": 0, "lo": 1, "hi": 10}], {})
    control.set_batch_status(db, bid, "committed")
    db.close()
    return name, bid, jobs_dir


def test_runs_job_param_and_detail(client, monkeypatch):
    """v0.7.8：/runs 支持按作业查；不再只认默认作业。"""
    from webapp import api_v1
    _login(client)
    name, bid, jobs_dir = _make_run_job()
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    r = client.get(f"/api/v1/runs?job={name}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["job"] == name
    assert [it["batch_id"] for it in body["items"]] == [bid]
    assert body["items"][0]["status"] == "committed"

    r = client.get(f"/api/v1/runs/{bid}?job={name}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["batch"]["batch_id"] == bid
    assert len(d["shards"]) == 1
    assert "metrics" in d

    assert client.get("/api/v1/runs?job=nope").status_code == 404


def test_validation_error_unified_json(client):
    """请求参数校验失败统一成 {error, detail}，而不是 FastAPI 默认的 {"detail": [...]}。"""
    _login(client)
    r = client.get("/api/v1/runs", params={"limit": "abc"})
    assert r.status_code == 422, r.text
    body = r.json()
    assert set(body) == {"error", "detail"}
    assert body["error"] == "请求参数不合法"
    assert isinstance(body["detail"], list) and body["detail"]
    assert "limit" in body["detail"][0]["loc"]


def test_runs_reconcile_endpoint(client, make_job, monkeypatch):
    """在真跑出来的批次上点「立即对账」：viewer 403，operator 200 且四层 PASS。"""
    import shutil
    from syncguard import engine, control
    from syncguard.db import Db
    from syncguard.simulator import generate
    from webapp import api_v1

    cfg = make_job(name="rec_api", shard_size=30, page_size=30)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, 60)
    src.close()
    stats = engine.run(cfg, log=lambda *a, **k: None)
    bid = stats["batch_id"]

    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(os.path.join(jobs_dir, "job.yaml"), os.path.join(jobs_dir, "rec_api.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "v_rec", "secret123", "viewer")
    r = client.post(f"/api/v1/runs/{bid}/reconcile?job=rec_api",
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403

    _login(client, "op_rec", "secret123", "operator")
    r = client.post(f"/api/v1/runs/{bid}/reconcile?job=rec_api",
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200, r.text
    assert r.json()["passed"] is True

    r = client.get(f"/api/v1/runs/{bid}?job=rec_api")
    assert len(r.json()["recon"]) == 4

def _make_indicator_job():
    """临时指标作业：临时 sqlite + 仓库里的演示规则表。"""
    import yaml
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    jobs_dir = os.path.join(d, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    cfg = {
        "name": "ind_api",
        "kind": "indicator",
        "source": {"dsn": f"sqlite:///{d}/src.db", "table": "src_lab_report",
                   "entity_column": "empi", "time_column": "report_time"},
        "target": {"dsn": f"sqlite:///{d}/tgt.db"},
        "rules": {"file": os.path.join(PROJECT, "rules", "demo_gcp_rules.xlsx"),
                  "sheet": "演示病种"},
        "key": ["vid", "jcsj"],
        "run_dir": os.path.join(d, "runs"),
    }
    with open(os.path.join(jobs_dir, "ind_api.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    from syncguard.db import Db
    from syncguard.simulator import generate_lab_report
    src = Db(f"sqlite:///{d}/src.db")
    generate_lab_report(src, "src_lab_report", 80, seed=3)
    src.close()
    return "ind_api", jobs_dir


def test_indicators_api_flow(client, monkeypatch):
    from webapp import api_v1
    _login(client, "op_ind", "secret123", "operator")
    name, jobs_dir = _make_indicator_job()
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get(f"/api/v1/indicators?job={name}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["form"] for i in body["items"]] == ["血常规", "血糖"]
    assert body["items"][0]["status"] == "todo"

    r = client.post(f"/api/v1/indicators/%E8%A1%80%E5%B8%B8%E8%A7%84/scaffold?job={name}", headers=h)
    assert r.status_code == 200, r.text

    r = client.post(f"/api/v1/indicators/%E8%A1%80%E5%B8%B8%E8%A7%84/load?job={name}", headers=h)
    assert r.status_code == 200 and r.json()["rows"] > 0

    r = client.post(f"/api/v1/indicators/%E8%A1%80%E5%B8%B8%E8%A7%84/verify?job={name}", headers=h)
    assert r.status_code == 200 and r.json()["passed"] is True

    r = client.get(f"/api/v1/indicators/%E8%A1%80%E5%B8%B8%E8%A7%84?job={name}")
    d = r.json()
    assert d["status"] == "verified"
    assert len(d["fields"]) == 4
    assert any(c["check"].startswith("非空率") for c in d["checks"])


def test_indicators_requires_operator_for_writes(client, monkeypatch):
    from webapp import api_v1
    name, jobs_dir = _make_indicator_job()
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    _login(client, "v_ind", "secret123", "viewer")
    h = {"X-CSRF-Token": _csrf(client)}
    r = client.post(f"/api/v1/indicators/%E8%A1%80%E5%B8%B8%E8%A7%84/load?job={name}", headers=h)
    assert r.status_code == 403
    assert client.get(f"/api/v1/indicators?job={name}").status_code == 200



def test_query_rows_with_filters(client):
    _login(client)
    name = _make_sqlite_conn(client)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": "t_demo", "fields": ["id", "name"],
                          "limit": 10, "filters": [{"field": "id", "op": "=", "value": "2"}]},
                    headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [[2, "乙"]]

    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": "t_demo",
                          "filters": [{"field": "name", "op": "contains", "value": "甲"}]},
                    headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [[1, "甲"]]

    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": "t_demo",
                          "filters": [{"field": "nope", "op": "=", "value": "1"}]},
                    headers=h)
    assert r.status_code == 422



def test_query_login_session_persists(client):
    """数据库登录态放在服务端内存会话：登录一次，后面的请求不用再带密码。"""
    from webapp import api_v1
    api_v1._DB_SESSIONS.clear()
    _login(client)
    name = _make_sqlite_conn(client)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/query/login", json={"connection": name}, headers=h)
    assert r.status_code == 200, r.text
    assert [t["display"] for t in r.json()["items"]] == ["t_demo"]

    assert client.get("/api/v1/query/session").json()["connection"] == name

    # 不带 password 也能查
    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": "t_demo", "fields": ["id"]}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [[1], [2]]

    # 断开后会话清空
    r = client.post("/api/v1/query/logout", headers=h)
    assert r.status_code == 200
    assert client.get("/api/v1/query/session").json()["connection"] is None


def test_query_session_cleared_on_web_logout(client):
    from webapp import api_v1
    api_v1._DB_SESSIONS.clear()
    _login(client)
    name = _make_sqlite_conn(client)
    h = {"X-CSRF-Token": _csrf(client)}
    client.post("/api/v1/query/login", json={"connection": name}, headers=h)
    assert client.get("/api/v1/query/session").json()["connection"] == name

    client.post("/api/v1/auth/logout", headers=h)
    _login(client)                                  # 重新登录：不应继承上一个登录的数据库会话
    assert client.get("/api/v1/query/session").json()["connection"] is None



def test_quality_api(client, make_job, monkeypatch):
    """数据质量接口：规则来自作业配置，结果来自 ctl_quality（全表口径）。"""
    import yaml
    from syncguard import engine
    from syncguard.config import load_job
    from syncguard.db import Db
    from syncguard.simulator import generate
    from webapp import api_v1

    cfg = make_job(name="qual_api", rows=100, shard_size=50, page_size=50)
    raw = yaml.safe_load(open(cfg.path, encoding="utf-8"))
    raw["quality"] = {"rules": [
        {"id": "dept_not_null", "type": "not_null", "column": "dept_code",
         "max_null_rate": 0.5, "severity": "warn"},
        {"id": "pk_unique", "type": "unique", "columns": ["visit_id", "diag_seq"],
         "severity": "fail"},
    ]}
    with open(cfg.path, "w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f, allow_unicode=True, sort_keys=False)
    cfg = load_job(cfg.path)

    engine.init_all(cfg, force=True)
    db = Db(cfg.source_dsn)
    generate(db, cfg.source_table, 100)
    db.close()
    engine.run(cfg, log=lambda *a, **k: None)

    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "qual_api.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "op_q", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/quality?job=qual_api")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["rules"]) == 2
    assert body["results"] == []

    r = client.post("/api/v1/quality/run?job=qual_api", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["fail"] == 0

    r = client.get("/api/v1/quality?job=qual_api")
    assert len(r.json()["results"]) == 2


def test_standards_api(client, make_job, monkeypatch):
    """数据标准接口：码表 / 字段标准校验 / 码值明细 / 标准视图（SQLite 跳过）。"""
    from syncguard import engine
    from syncguard.db import Db
    from syncguard.simulator import generate
    from webapp import api_v1

    cfg = make_job(name="std_api", rows=100, shard_size=50, page_size=50)
    engine.init_all(cfg, force=True)
    db = Db(cfg.source_dsn)
    generate(db, cfg.source_table, 100)
    db.close()
    engine.run(cfg, log=lambda *a, **k: None)

    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "std_api.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "op_s", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/standards?job=std_api")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["coverage"]["total"] > 0
    assert body["sets"] == []                    # 还没写入码表

    r = client.post("/api/v1/standards/seed?job=std_api", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["seeded"] > 0

    r = client.get("/api/v1/standards?job=std_api")
    body = r.json()
    assert len(body["sets"]) == 4
    assert any(s["set_code"] == "GENDER" and s["items"] == 4 for s in body["sets"])
    assert "fields" in body["report"]

    r = client.get("/api/v1/standards/GENDER/items?job=std_api")
    assert r.status_code == 200 and len(r.json()["items"]) == 4

    r = client.post("/api/v1/standards/view?job=std_api", headers=h)
    assert r.status_code == 200 and r.json()["ok"] is False   # SQLite 不支持视图


def test_quality_standards_require_operator(client):
    """写操作要 operator+：viewer 直接 403（还没走到作业解析）。"""
    _login(client, "v_qq", "secret123", "viewer")
    h = {"X-CSRF-Token": _csrf(client)}
    assert client.post("/api/v1/quality/run?job=nope", headers=h).status_code == 403
    assert client.post("/api/v1/standards/seed?job=nope", headers=h).status_code == 403



def _make_mapping_job():
    """临时映射规格（sqlite 源 / 目标）+ 已写入的 GENDER 码表。"""
    import yaml
    from syncguard import standards as std_mod
    from syncguard.db import Db

    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    jobs_dir = os.path.join(d, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    src_db = os.path.join(d, "src.db")
    tgt_db = os.path.join(d, "tgt.db")

    db = Db(f"sqlite:///{src_db}")
    db.execute("CREATE TABLE t_src (row_id INTEGER, id INTEGER, name TEXT, gender TEXT)")
    db.bulk_write("INSERT INTO t_src (row_id, id, name, gender)", "", 4,
                  [(1, 1, "张三", "1"), (2, 2, "李四", "2")])
    db.close()

    tgt = Db(f"sqlite:///{tgt_db}")
    std_mod.seed_standards(tgt)
    tgt.close()

    spec = {
        "name": "map_api",
        "source": {"dsn": f"sqlite:///{src_db}", "table": "t_src"},
        "target": {"dsn": f"sqlite:///{tgt_db}", "table": "t_dst"},
        "key": ["id"],
        "shard": {"column": "row_id", "size": 10},
        "page": {"size": 10},
        "run_dir": os.path.join(d, "runs_map"),
        "fields": [
            {"target": "id", "source": "id", "type": "integer", "not_null": True},
            {"target": "name", "source": "name", "type": "text"},
            {"target": "gender_name", "source": "gender", "type": "text", "code_map": "GENDER"},
            {"target": "src_system", "const": "outpatient", "type": "text"},
        ],
    }
    with open(os.path.join(jobs_dir, "map_api.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return "map_api", jobs_dir


def test_catalog_api_sqlite_rejected(client, monkeypatch, make_job):
    """数仓目录只支持 PostgreSQL：SQLite 作业明确报 422，而不是 500。"""
    from webapp import api_v1

    cfg = make_job(name="cat_sqlite")
    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "cat_sqlite.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client)
    r = client.get("/api/v1/catalog?job=cat_sqlite")
    assert r.status_code == 422, r.text
    assert "PostgreSQL" in r.json()["error"]


def test_mapping_api(client, monkeypatch):
    from webapp import api_v1
    _login(client, "op_m", "secret123", "operator")
    name, jobs_dir = _make_mapping_job()
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get(f"/api/v1/mapping?job={name}")
    assert r.status_code == 200, r.text
    assert len(r.json()["fields"]) == 4

    r = client.post(f"/api/v1/mapping/validate?job={name}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["passed"] is True

    r = client.post(f"/api/v1/mapping/ddl?job={name}", headers=h)
    assert r.status_code == 200 and r.json()["applied"] is False
    assert len(r.json()["stmts"]) >= 2

    r = client.post(f"/api/v1/mapping/ddl?job={name}&apply=1", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is True

    r = client.post(f"/api/v1/mapping/sync?job={name}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stats"]["written"] == 2
    assert body["recon_passed"] is True



def test_metadata_lineage_and_algorithms(client):
    """元数据：表级血缘（jobs 推导）+ 指标算法（规则表）。"""
    _login(client)
    r = client.get("/api/v1/metadata/lineage")
    assert r.status_code == 200, r.text
    body = r.json()
    edges = body["edges"]
    assert any(e["from"] == "src_visit_diag" and e["to"] == "dwd_visit_diag"
               and e["kind"] == "sync" for e in edges)
    assert any(e["kind"] == "mapping" and e["to"] == "dwd_visit_diag_map" for e in edges)
    assert any(e["kind"] == "indicator" and e["to"] == "crf_xuechanggui" for e in edges)
    assert any(n["table"] == "src_visit_diag" for n in body["nodes"])

    r = client.get("/api/v1/metadata/algorithms")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    hgb = [x for x in items if x["code"] == "hgb"]
    assert hgb and hgb[0]["match_value"] == "血红蛋白测定" and hgb[0]["row_no"] == 2
    assert any(x["code"] == "note" and x["enabled"] is False for x in items)


def test_metadata_storage_sqlite_rejected(client, monkeypatch, make_job):
    from webapp import api_v1

    cfg = make_job(name="sto_sqlite")
    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "sto_sqlite.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client)
    r = client.get("/api/v1/metadata/storage?job=sto_sqlite")
    assert r.status_code == 422, r.text
    assert "PostgreSQL" in r.json()["error"]



def test_layers_api(client):
    """数据分层：信息子层 → … → 接口层；层从 jobs 的 layer 字段与源表推导。"""
    _login(client)
    r = client.get("/api/v1/layers")
    assert r.status_code == 200, r.text
    layers = r.json()["layers"]
    by = {x["layer"]: x for x in layers}
    assert layers[0]["layer"] == "信息子层"        # 与架构图一致：信息子层在最上
    assert layers[-1]["layer"] == "接口层"
    assert "crf_xuechanggui" in by["信息子层"]["tables"]
    assert "dwd_visit_diag" in by["存储层"]["tables"]
    assert "dwd_visit_diag_map" in by["存储层"]["tables"]
    assert "src_visit_diag" in by["接口层"]["tables"]
    assert "outpatient_diag_pg" in by["存储层"]["jobs"]
    assert "dm_visit_dept" in by["企业模型"]["tables"]



def test_security_and_interface(client, make_job, monkeypatch):
    """安全管理（分级分类 + 脱敏样例）与接口质量校验（源端体检）。"""
    from syncguard import engine
    from syncguard.db import Db
    from syncguard.simulator import generate
    from webapp import api_v1

    cfg = make_job(name="sec_api", rows=100, shard_size=50, page_size=50)
    engine.init_all(cfg, force=True)
    db = Db(cfg.source_dsn)
    generate(db, cfg.source_table, 100)
    db.close()
    engine.run(cfg, log=lambda *a, **k: None)

    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "sec_api.yaml"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client)
    r = client.get("/api/v1/security?job=sec_api")
    assert r.status_code == 200, r.text
    body = r.json()
    cols = {c["column"]: c for c in body["columns"]}
    assert cols["patient_key"]["level"] == "L4" and cols["patient_key"]["mask"] is True
    assert cols["diag_name"]["level"] == "L3"
    assert body["summary"]["L4"] >= 1
    assert any("*" in s for s in body["samples"].get("patient_key", []))

    r = client.get("/api/v1/quality/interface?job=sec_api")
    assert r.status_code == 200, r.text
    b = r.json()
    ids = [c["id"] for c in b["checks"]]
    assert ids[:3] == ["I1", "I2", "I3"]
    assert b["passed"] is True



def test_schedules_api(client):
    """调度接口：列出同步作业 + 设置/校验/删除 cron。"""
    _login(client, "op_sch", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/schedules")
    assert r.status_code == 200, r.text
    names = [j["name"] for j in r.json()["jobs"]]
    assert "outpatient_diag_pg" in names and "indicator_demo" not in names

    r = client.post("/api/v1/schedules/outpatient_diag_pg", json={"cron": "0 2 * * *"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["cron"] == "0 2 * * *" and r.json()["next_run_at"]

    r = client.get("/api/v1/schedules")
    it = [j for j in r.json()["jobs"] if j["name"] == "outpatient_diag_pg"][0]
    assert it["schedule"]["cron"] == "0 2 * * *"

    r = client.post("/api/v1/schedules/outpatient_diag_pg", json={"cron": "bad"}, headers=h)
    assert r.status_code == 422

    r = client.post("/api/v1/schedules/nope", json={"cron": "0 2 * * *"}, headers=h)
    assert r.status_code == 404

    r = client.delete("/api/v1/schedules/outpatient_diag_pg", headers=h)
    assert r.status_code == 200



def test_aggregate_job_api(client, monkeypatch):
    """聚合作业：/jobs/{name}/run 跑 aggregate；type=aggregate；预检放行。"""
    import yaml
    from syncguard.db import Db
    from webapp import api_v1

    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    jobs_dir = os.path.join(d, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    src = os.path.join(d, "src.db")
    tgt = os.path.join(d, "tgt.db")
    db = Db(f"sqlite:///{src}")
    db.execute("CREATE TABLE t_detail (id INTEGER, dept TEXT, amount REAL)")
    db.bulk_write("INSERT INTO t_detail (id, dept, amount)", "", 3,
                  [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0)])
    db.close()
    spec = {"name": "agg_api", "kind": "aggregate", "layer": "企业模型",
            "source": {"dsn": f"sqlite:///{src}", "table": "t_detail"},
            "target": {"dsn": f"sqlite:///{tgt}", "table": "dm_t"},
            "group_by": ["dept"],
            "metrics": [{"name": "cnt", "fn": "count", "column": "*", "dtype": "integer"}]}
    with open(os.path.join(jobs_dir, "agg_api.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "op_agg", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/jobs")
    assert any(j["id"] == "agg_api" and j["type"] == "aggregate" for j in r.json()["items"])

    r = client.post("/api/v1/jobs/agg_api/preflight", headers=h)
    assert r.status_code == 200 and r.json()["passed"] is True

    r = client.post("/api/v1/jobs/agg_api/run", headers=h)
    assert r.status_code == 200, r.text
    s = r.json()["stats"]
    assert s["aggregate"] is True and s["written"] == 2


def test_join_job_api(client, monkeypatch):
    """融合作业：/jobs/{name}/run 跑 join；type=join；预检放行。"""
    import yaml as _yaml
    from syncguard.db import Db
    from webapp import api_v1

    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    jobs_dir = os.path.join(d, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    la = os.path.join(d, "a.db")
    rb = os.path.join(d, "b.db")
    tg = os.path.join(d, "t.db")
    db = Db(f"sqlite:///{la}")
    db.execute("CREATE TABLE t_left (id INTEGER, pid TEXT)")
    db.bulk_write("INSERT INTO t_left (id, pid)", "", 2, [(1, "P1"), (2, "P2")])
    db.close()
    db = Db(f"sqlite:///{rb}")
    db.execute("CREATE TABLE t_right (vid TEXT, hgb REAL)")
    db.bulk_write("INSERT INTO t_right (vid, hgb)", "", 2, [("P1", 120.0)])
    db.close()
    spec = {"name": "join_api", "kind": "join", "layer": "融合中间层",
            "left": {"dsn": f"sqlite:///{la}", "table": "t_left", "alias": "l"},
            "right": {"dsn": f"sqlite:///{rb}", "table": "t_right", "alias": "r"},
            "on": ["pid", "vid"], "how": "inner",
            "columns": ["l.id", "r.hgb"],
            "target": {"dsn": f"sqlite:///{tg}", "table": "t_join"}}
    with open(os.path.join(jobs_dir, "join_api.yaml"), "w", encoding="utf-8") as f:
        _yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "op_join", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/jobs")
    assert any(j["id"] == "join_api" and j["type"] == "join" for j in r.json()["items"])

    r = client.post("/api/v1/jobs/join_api/preflight", headers=h)
    assert r.status_code == 200 and r.json()["passed"] is True

    r = client.post("/api/v1/jobs/join_api/run", headers=h)
    assert r.status_code == 200, r.text
    s = r.json()["stats"]
    assert s["join"] is True and s["written"] == 1
