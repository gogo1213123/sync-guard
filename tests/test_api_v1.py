"""v1 API 测试（PostgreSQL 隔离 schema sg_test）。"""
import os
import shutil
import uuid
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import pytest
import yaml

from syncguard import auth

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "api")


def _split_dsn_password(dsn):
    """把 DSN 里的密码拆出来：连接档案不落盘密码，查询 API 在请求中临时传入。"""
    u = urlsplit(dsn)
    if u.password is None:
        return dsn, None
    user = quote(unquote(u.username or ""), safe="")
    host = u.hostname or ""
    netloc = f"{user}@{host}" + (f":{u.port}" if u.port else "")
    clean = urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment))
    return clean, unquote(u.password)


def _body_with_password(body, password):
    if password:
        body = dict(body)
        body["password"] = password
    return body


def _publish_job(cfg, jobs_dir):
    """把 make_job 生成的 YAML 复制到临时 jobs 目录，供 API 按名称查找。"""
    os.makedirs(jobs_dir, exist_ok=True)
    dst = os.path.join(jobs_dir, f"{cfg.name}.yaml")
    if os.path.abspath(dst) != os.path.abspath(cfg.path):
        shutil.copy(cfg.path, dst)
    return jobs_dir


@pytest.fixture()
def workdir():
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def schema(pg_src_dsn):
    """测试 DSN 实际生效的 schema（默认 sg_test，可由环境变量覆盖）。"""
    from syncguard.db import Db

    db = Db(pg_src_dsn)
    try:
        return db.scalar("SELECT current_schema()")
    finally:
        db.close()


@pytest.fixture()
def client(monkeypatch, make_job):
    pytest.importorskip("fastapi.testclient")
    pytest.importorskip("httpx")
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    jobs_dir = os.path.join(d, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)

    cfg = make_job(name="api_default", rows=50, shard_size=25, page_size=25)
    job_path = os.path.join(jobs_dir, "api_default.yaml")
    shutil.copy(cfg.path, job_path)
    monkeypatch.setenv("SYNCGUARD_JOB", job_path)

    from fastapi.testclient import TestClient
    from webapp import api_tasks, api_v1
    from webapp.app import app

    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    api_v1._DB_SESSIONS.clear()
    yield TestClient(app, follow_redirects=False)
    api_v1._DB_SESSIONS.clear()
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
    assert any(it["name"] == "demo_pg_src" for it in items)


def test_create_connection_requires_admin(client):
    _login(client, "op1", "secret123", "operator")
    r = client.post("/api/v1/connections",
                    json={"name": "x", "dsn": "postgresql://u@127.0.0.1:5432/db"},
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
                    json={"name": "no_csrf", "dsn": "postgresql://u@127.0.0.1:5432/db"})
    assert r.status_code == 403


def test_jobs_list(client):
    _login(client)
    from webapp import api_v1
    with open(os.path.join(api_v1.JOBS_DIR, "map_demo.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump({"name": "map_demo", "fields": [{"from": "a", "to": "b"}]},
                       f, allow_unicode=True, sort_keys=False)
    r = client.get("/api/v1/jobs")
    assert r.status_code == 200
    items = r.json()["items"]
    ids = {it["id"] for it in items}
    assert "api_default" in ids
    assert any(it["id"] == "api_default" and it["type"] == "sync" for it in items)
    assert any(it["id"] == "map_demo" and it["type"] == "mapping" for it in items)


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
    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    _login(client, "op2", "secret123", "operator")
    r = client.post("/api/v1/jobs/pf_api/preflight",
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200
    assert "checks" in r.json()


def test_run_forbidden_for_viewer(client):
    _login(client, "vw1", "secret123", "viewer")
    r = client.post("/api/v1/jobs/api_default/run",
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


def test_connection_test_endpoint(client, pg_src_dsn):
    """已保存连接测试：operator+ 可连，viewer 403；DSN 密码只在请求时临时传入。"""
    clean_dsn, password = _split_dsn_password(pg_src_dsn)
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}
    r = client.post("/api/v1/connections", json={"name": "pg_live", "dsn": clean_dsn},
                    headers=h)
    assert r.status_code == 201, r.text

    _login(client, "op_conn", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}
    r = client.post("/api/v1/connections/pg_live/test",
                    json=_body_with_password({}, password), headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["dialect"] == "postgres"

    _login(client, "vw_conn", "secret123", "viewer")
    r = client.post("/api/v1/connections/pg_live/test",
                    json=_body_with_password({}, password),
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
                    json={"name": "tmp_local", "dsn": "postgresql://u@127.0.0.1:5432/tmp_local"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 201, r.text
    r2 = client.delete("/api/v1/connections/tmp_local",
                       headers={"X-CSRF-Token": _csrf(client)})
    assert r2.status_code == 200, r2.text
    from syncguard import connstore as cs
    with pytest.raises(cs.ConnError):
        cs.find("tmp_local")


def _make_query_conn(client, pg_src_dsn, name="q_pg"):
    """在测试 schema 建 t_demo，并把无密码 DSN 登记成 local 连接档案。"""
    from syncguard.db import Db

    clean_dsn, password = _split_dsn_password(pg_src_dsn)
    db = Db(pg_src_dsn)
    try:
        db.execute("CREATE TABLE t_demo (id INTEGER PRIMARY KEY, name TEXT)")
        db.bulk_write("INSERT INTO t_demo (id, name)", "", 2, [(1, "甲"), (2, "乙")])
    finally:
        db.close()
    r = client.post("/api/v1/connections",
                    json={"name": name, "dsn": clean_dsn},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 201, r.text
    return name, password


def test_query_requires_login(client):
    r = client.post("/api/v1/query/tables", json={"connection": "no_such_conn"})
    assert r.status_code == 401


def test_query_requires_csrf(client):
    _login(client)
    r = client.post("/api/v1/query/tables", json={"connection": "no_such_conn"})
    assert r.status_code == 403


def test_query_tables_columns_rows(client, pg_src_dsn, schema):
    _login(client)
    name, password = _make_query_conn(client, pg_src_dsn)
    h = {"X-CSRF-Token": _csrf(client)}
    table = f"{schema}.t_demo"

    r = client.post("/api/v1/query/tables",
                    json=_body_with_password({"connection": name}, password), headers=h)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [t["display"] for t in items if t["schema"] == schema] == [table]

    r = client.post("/api/v1/query/columns",
                    json=_body_with_password({"connection": name, "table": table}, password),
                    headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["table"] == table
    assert [c["name"] for c in r.json()["columns"]] == ["id", "name"]

    r = client.post("/api/v1/query/rows",
                    json=_body_with_password(
                        {"connection": name, "table": table, "fields": ["name"], "limit": 10},
                        password),
                    headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["columns"] == ["name"]
    assert {row[0] for row in body["rows"]} == {"甲", "乙"}
    assert body["row_count"] == 2


def test_query_unknown_connection_404(client):
    _login(client)
    r = client.post("/api/v1/query/tables", json={"connection": "nope"},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 404


def test_query_unknown_table_404(client, pg_src_dsn):
    _login(client)
    name, password = _make_query_conn(client, pg_src_dsn)
    missing = "nope_" + uuid.uuid4().hex[:8]
    r = client.post("/api/v1/query/rows",
                    json=_body_with_password({"connection": name, "table": missing}, password),
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 404


def test_query_allows_viewer(client, pg_src_dsn):
    """查询是只读操作，viewer 也能用。"""
    _login(client)
    name, password = _make_query_conn(client, pg_src_dsn)
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
    _login(client, "v1", "secret123", "viewer")
    r = client.post("/api/v1/query/tables",
                    json=_body_with_password({"connection": name}, password),
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200, r.text


def _make_run_job(make_job):
    """临时 PG 作业 + 一条已提交批次（只给 /runs 接口用）。"""
    from syncguard import control
    from syncguard.db import Db

    cfg = make_job(name="api_run")
    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
    tgt = Db(cfg.target_dsn)
    try:
        control.ensure_control(tgt)
        bid = control.create_batch(tgt, cfg.name, [{"shard_no": 0, "lo": 1, "hi": 10}], {})
        control.set_batch_status(tgt, bid, "committed")
    finally:
        tgt.close()
    return cfg.name, bid, jobs_dir


def test_runs_job_param_and_detail(client, monkeypatch, make_job):
    """v0.7.8：/runs 支持按作业查；不再只认默认作业。"""
    from webapp import api_v1
    _login(client)
    name, bid, jobs_dir = _make_run_job(make_job)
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


def test_runs_accepts_mapping_spec(client, monkeypatch, workdir, pg_src_dsn, pg_dst_dsn):
    """运行记录：映射规格（带 fields、没有 columns）不再报 ConfigError（v2.0.0）。"""
    from webapp import api_v1

    jobs_dir = os.path.join(workdir, "runs_map_jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    spec = {
        "name": "map_run",
        "source": {"dsn": pg_src_dsn, "table": "t_src"},
        "target": {"dsn": pg_dst_dsn, "table": "t_dst"},
        "key": ["id"],
        "shard": {"column": "row_id", "size": 10},
        "fields": [{"target": "id", "source": "id", "type": "integer"}],
    }
    with open(os.path.join(jobs_dir, "map_run.yaml"), "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.delenv("SYNCGUARD_JOB", raising=False)

    _login(client)
    # 不传 job：默认作业不再把映射规格当同步作业 → 不报 ConfigError
    r = client.get("/api/v1/runs")
    assert r.status_code == 200, r.text
    body = r.json()
    assert not body.get("warning"), body
    assert body["items"] == []
    # 显式选映射作业：能读配置（mp.load_mapping），返回空批次列表
    r = client.get("/api/v1/runs?job=map_run")
    assert r.status_code == 200, r.text
    body = r.json()
    assert not body.get("warning"), body
    assert body["job"] == "map_run"
    assert body["items"] == []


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
    from syncguard import engine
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

    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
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

def _make_indicator_job(workdir, pg_src_dsn, pg_dst_dsn):
    """临时指标作业：测试 schema 的 PG 源 / 目标 + 仓库里的演示规则表。"""
    from syncguard.db import Db
    from syncguard.simulator import generate_lab_report

    jobs_dir = os.path.join(workdir, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    src = Db(pg_src_dsn)
    try:
        generate_lab_report(src, "src_lab_report", 80, seed=3)
    finally:
        src.close()
    cfg = {
        "name": "ind_api",
        "kind": "indicator",
        "source": {"dsn": pg_src_dsn, "table": "src_lab_report",
                   "entity_column": "empi", "time_column": "report_time"},
        "target": {"dsn": pg_dst_dsn},
        "rules": {"file": os.path.join(PROJECT, "rules", "demo_gcp_rules.xlsx"),
                  "sheet": "演示病种"},
        "key": ["vid", "jcsj"],
        "run_dir": os.path.join(workdir, "runs"),
    }
    with open(os.path.join(jobs_dir, "ind_api.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    return "ind_api", jobs_dir


def test_indicators_api_flow(client, monkeypatch, workdir, pg_src_dsn, pg_dst_dsn):
    from webapp import api_v1
    _login(client, "op_ind", "secret123", "operator")
    name, jobs_dir = _make_indicator_job(workdir, pg_src_dsn, pg_dst_dsn)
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


def test_indicators_requires_operator_for_writes(client, monkeypatch, workdir,
                                                pg_src_dsn, pg_dst_dsn):
    from webapp import api_v1
    name, jobs_dir = _make_indicator_job(workdir, pg_src_dsn, pg_dst_dsn)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    _login(client, "v_ind", "secret123", "viewer")
    h = {"X-CSRF-Token": _csrf(client)}
    r = client.post(f"/api/v1/indicators/%E8%A1%80%E5%B8%B8%E8%A7%84/load?job={name}", headers=h)
    assert r.status_code == 403
    assert client.get(f"/api/v1/indicators?job={name}").status_code == 200



def test_query_rows_with_filters(client, pg_src_dsn, schema):
    _login(client)
    name, password = _make_query_conn(client, pg_src_dsn)
    table = f"{schema}.t_demo"
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/query/rows",
                    json=_body_with_password(
                        {"connection": name, "table": table, "fields": ["id", "name"],
                         "limit": 10,
                         "filters": [{"field": "id", "op": "=", "value": "2"}]},
                        password),
                    headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [[2, "乙"]]

    r = client.post("/api/v1/query/rows",
                    json=_body_with_password(
                        {"connection": name, "table": table,
                         "filters": [{"field": "name", "op": "contains", "value": "甲"}]},
                        password),
                    headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [[1, "甲"]]

    r = client.post("/api/v1/query/rows",
                    json=_body_with_password(
                        {"connection": name, "table": table,
                         "filters": [{"field": "nope", "op": "=", "value": "1"}]},
                        password),
                    headers=h)
    assert r.status_code == 422


def test_query_login_session_persists(client, pg_src_dsn, schema):
    """数据库登录态放在服务端内存会话：登录一次，后面的请求不用再带密码。"""
    from webapp import api_v1
    api_v1._DB_SESSIONS.clear()
    _login(client)
    name, password = _make_query_conn(client, pg_src_dsn)
    table = f"{schema}.t_demo"
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/query/login",
                    json=_body_with_password({"connection": name}, password), headers=h)
    assert r.status_code == 200, r.text
    assert table in [t["display"] for t in r.json()["items"]]

    assert client.get("/api/v1/query/session").json()["connection"] == name

    # 不带 password 也能查（服务端内存会话已保存口令）
    r = client.post("/api/v1/query/rows",
                    json={"connection": name, "table": table, "fields": ["id"]}, headers=h)
    assert r.status_code == 200, r.text
    assert sorted(row[0] for row in r.json()["rows"]) == [1, 2]

    # 断开后会话清空
    r = client.post("/api/v1/query/logout", headers=h)
    assert r.status_code == 200
    assert client.get("/api/v1/query/session").json()["connection"] is None


def test_query_session_cleared_on_web_logout(client, pg_src_dsn):
    from webapp import api_v1
    api_v1._DB_SESSIONS.clear()
    _login(client)
    name, password = _make_query_conn(client, pg_src_dsn)
    h = {"X-CSRF-Token": _csrf(client)}
    client.post("/api/v1/query/login",
                json=_body_with_password({"connection": name}, password), headers=h)
    assert client.get("/api/v1/query/session").json()["connection"] == name

    client.post("/api/v1/auth/logout", headers=h)
    _login(client)                                  # 重新登录：不应继承上一个登录的数据库会话
    assert client.get("/api/v1/query/session").json()["connection"] is None



def test_quality_api(client, make_job, monkeypatch):
    """数据质量接口：规则来自作业配置，结果来自 ctl_quality（全表口径）。"""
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

    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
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
    """数据标准接口：码表 / 字段标准校验 / 码值明细 / 标准视图。"""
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

    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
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
    assert r.status_code == 200 and r.json()["ok"] is True
    tgt = Db(cfg.target_dsn)
    try:
        assert tgt.scalar("SELECT COUNT(*) FROM v_dwd_visit_diag_std") == 100
    finally:
        tgt.close()


def test_quality_standards_require_operator(client):
    """写操作要 operator+：viewer 直接 403（还没走到作业解析）。"""
    _login(client, "v_qq", "secret123", "viewer")
    h = {"X-CSRF-Token": _csrf(client)}
    assert client.post("/api/v1/quality/run?job=nope", headers=h).status_code == 403
    assert client.post("/api/v1/standards/seed?job=nope", headers=h).status_code == 403



def _make_mapping_job(workdir, pg_src_dsn, pg_dst_dsn):
    """临时映射规格（PG 测试 schema）+ 已写入的 GENDER 码表。"""
    from syncguard import standards as std_mod
    from syncguard.db import Db

    jobs_dir = os.path.join(workdir, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    src = Db(pg_src_dsn)
    try:
        src.execute("CREATE TABLE t_src (row_id INTEGER, id INTEGER, name TEXT, gender TEXT)")
        src.bulk_write("INSERT INTO t_src (row_id, id, name, gender)", "", 4,
                       [(1, 1, "张三", "1"), (2, 2, "李四", "2")])
    finally:
        src.close()

    tgt = Db(pg_dst_dsn)
    try:
        std_mod.seed_standards(tgt)
    finally:
        tgt.close()

    run_dir = os.path.join(workdir, "runs_map")
    os.makedirs(run_dir, exist_ok=True)
    spec = {
        "name": "map_api",
        "source": {"dsn": pg_src_dsn, "table": "t_src"},
        "target": {"dsn": pg_dst_dsn, "table": "t_dst"},
        "key": ["id"],
        "shard": {"column": "row_id", "size": 10},
        "page": {"size": 10},
        "run_dir": run_dir,
        "fields": [
            {"target": "id", "source": "id", "type": "integer", "not_null": True},
            {"target": "name", "source": "name", "type": "text"},
            {"target": "gender_name", "source": "gender", "type": "text", "code_map": "GENDER"},
            {"target": "src_system", "const": "outpatient", "type": "text"},
        ],
    }
    with open(os.path.join(jobs_dir, "map_api.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return "map_api", jobs_dir


def test_catalog_api_pg(client, monkeypatch, make_job, schema):
    """数仓目录在 PG 测试 schema 上扫描 / 单表详情 / 快照；不碰 public。"""
    from syncguard import catalog as cat
    from syncguard import engine
    from syncguard.db import Db
    from syncguard.simulator import generate
    from webapp import api_v1

    cfg = make_job(name="cat_pg", rows=20, shard_size=20, page_size=20)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, 20)
    finally:
        src.close()
    engine.run(cfg, log=lambda *a, **k: None)

    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    # catalog.scan 默认扫描 public；本测试把入口限定到隔离 schema，避免触碰演示库。
    orig_scan = cat.scan
    monkeypatch.setattr(cat, "scan", lambda db, schemas=None: orig_scan(db, (schema,)))

    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/catalog?job=cat_pg")
    assert r.status_code == 200, r.text
    body = r.json()
    by_table = {t["table"]: t for t in body["tables"]}
    assert "dwd_visit_diag" in by_table
    assert by_table["dwd_visit_diag"]["schema"] == schema
    assert body["coverage"]["total_cols"] > 0
    assert body["latest"] is None

    r = client.get("/api/v1/catalog/table",
                   params={"schema": schema, "table": "dwd_visit_diag", "job": "cat_pg"})
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["row_count"] == 20
    assert detail["indexes"]

    r = client.get("/api/v1/catalog/table",
                   params={"schema": schema, "table": "no_such_table", "job": "cat_pg"})
    assert r.status_code == 404

    r = client.post("/api/v1/catalog/snapshot?job=cat_pg", headers=h)
    assert r.status_code == 200, r.text
    snap = r.json()
    assert snap["first_snapshot"] is True
    assert snap["tables"] >= 1
    r = client.get("/api/v1/catalog?job=cat_pg")
    assert r.json()["latest"] is not None


def test_mapping_api(client, monkeypatch, workdir, pg_src_dsn, pg_dst_dsn):
    from webapp import api_v1
    _login(client, "op_m", "secret123", "operator")
    name, jobs_dir = _make_mapping_job(workdir, pg_src_dsn, pg_dst_dsn)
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



def test_metadata_lineage_and_algorithms(client, monkeypatch):
    """元数据：表级血缘（jobs 推导）+ 指标算法（规则表）。"""
    from webapp import api_v1
    # 血缘 / 分层只读示例作业目录 examples/jobs/*.yaml，不连接数据库，也不写演示 schema。
    monkeypatch.setattr(api_v1, "JOBS_DIR", os.path.join(PROJECT, "examples", "jobs"))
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


def test_metadata_storage_pg_snapshots(client, monkeypatch, make_job, schema):
    """存储周期接口：从测试 schema 的目录快照计算用量和增量。"""
    from syncguard import catalog as cat
    from syncguard.db import Db
    from webapp import api_v1

    cfg = make_job(name="sto_pg")
    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)

    tgt = Db(cfg.target_dsn)
    try:
        cat.ensure_catalog(tgt)
        for snap, taken, rows, size in (
            ("S1", "2026-01-01T00:00:00Z", 100, 1000),
            ("S2", "2026-01-02T00:00:00Z", 140, 1500),
        ):
            tgt.execute(
                "INSERT INTO ctl_catalog_snapshot(snap_id, taken_at, db_name, schema_name, "
                "table_name, relkind, row_estimate, total_bytes, column_count, table_comment) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (snap, taken, "syncguard_dst", schema, "dwd_visit_diag", "r",
                 rows, size, 13, "test"),
            )
    finally:
        tgt.close()

    _login(client)
    r = client.get("/api/v1/metadata/storage?job=sto_pg")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["snapshot_count"] == 2
    assert body["total_rows"] == 140
    assert body["total_bytes"] == 1500
    assert len(body["tables"]) == 1
    t = body["tables"][0]
    assert t["table"] == f"{schema}.dwd_visit_diag"
    assert t["rows"] == 140 and t["bytes"] == 1500
    assert t["growth_rows"] == 40 and t["growth_size"] == "500 B"
    assert t["pct"] == 100.0



def test_layers_api(client, monkeypatch):
    """数据分层：信息子层 → … → 接口层；层从 jobs 的 layer 字段与源表推导。"""
    from webapp import api_v1
    monkeypatch.setattr(api_v1, "JOBS_DIR", os.path.join(PROJECT, "examples", "jobs"))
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

    jobs_dir = _publish_job(cfg, os.path.dirname(cfg.run_dir))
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
    """调度接口：列出同步作业 + 设置/校验/删除 cron（隔离 jobs 目录）。"""
    from webapp import api_v1

    _login(client, "op_sch", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}
    with open(os.path.join(api_v1.JOBS_DIR, "indicator_demo.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump({"name": "indicator_demo", "kind": "indicator"},
                       f, allow_unicode=True, sort_keys=False)

    r = client.get("/api/v1/schedules")
    assert r.status_code == 200, r.text
    names = [j["name"] for j in r.json()["jobs"]]
    assert "api_default" in names and "indicator_demo" not in names

    r = client.post("/api/v1/schedules/api_default", json={"cron": "0 2 * * *"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["cron"] == "0 2 * * *" and r.json()["next_run_at"]

    r = client.get("/api/v1/schedules")
    it = [j for j in r.json()["jobs"] if j["name"] == "api_default"][0]
    assert it["schedule"]["cron"] == "0 2 * * *"

    r = client.post("/api/v1/schedules/api_default", json={"cron": "bad"}, headers=h)
    assert r.status_code == 422

    r = client.post("/api/v1/schedules/nope", json={"cron": "0 2 * * *"}, headers=h)
    assert r.status_code == 404

    r = client.delete("/api/v1/schedules/api_default", headers=h)
    assert r.status_code == 200



def _make_aggregate_job(workdir, pg_src_dsn, pg_dst_dsn):
    from syncguard.db import Db

    jobs_dir = os.path.join(workdir, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    src = Db(pg_src_dsn)
    try:
        src.execute("CREATE TABLE t_detail (id INTEGER, dept TEXT, amount DOUBLE PRECISION)")
        src.bulk_write("INSERT INTO t_detail (id, dept, amount)", "", 3,
                       [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0)])
    finally:
        src.close()
    spec = {"name": "agg_api", "kind": "aggregate", "layer": "企业模型",
            "source": {"dsn": pg_src_dsn, "table": "t_detail"},
            "target": {"dsn": pg_dst_dsn, "table": "dm_t"},
            "group_by": ["dept"],
            "metrics": [{"name": "cnt", "fn": "count", "column": "*", "dtype": "integer"}]}
    with open(os.path.join(jobs_dir, "agg_api.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return jobs_dir


def test_aggregate_job_api(client, monkeypatch, workdir, pg_src_dsn, pg_dst_dsn):
    """聚合作业：/jobs/{name}/run 跑 aggregate；type=aggregate；预检放行。"""
    from syncguard.db import Db
    from webapp import api_v1

    jobs_dir = _make_aggregate_job(workdir, pg_src_dsn, pg_dst_dsn)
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
    tgt = Db(pg_dst_dsn)
    try:
        assert tgt.scalar("SELECT COUNT(*) FROM dm_t") == 2
    finally:
        tgt.close()


def _make_join_job(workdir, pg_src_dsn, pg_dst_dsn):
    from syncguard.db import Db

    jobs_dir = os.path.join(workdir, "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    src = Db(pg_src_dsn)
    try:
        src.execute("CREATE TABLE t_left (id INTEGER, pid TEXT)")
        src.bulk_write("INSERT INTO t_left (id, pid)", "", 2, [(1, "P1"), (2, "P2")])
        src.execute("CREATE TABLE t_right (vid TEXT, hgb DOUBLE PRECISION)")
        src.bulk_write("INSERT INTO t_right (vid, hgb)", "", 2, [("P1", 120.0)])
    finally:
        src.close()
    spec = {"name": "join_api", "kind": "join", "layer": "融合中间层",
            "left": {"dsn": pg_src_dsn, "table": "t_left", "alias": "l"},
            "right": {"dsn": pg_src_dsn, "table": "t_right", "alias": "r"},
            "on": ["pid", "vid"], "how": "inner",
            "columns": ["l.id", "r.hgb"],
            "target": {"dsn": pg_dst_dsn, "table": "t_join"}}
    with open(os.path.join(jobs_dir, "join_api.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return jobs_dir


def test_join_job_api(client, monkeypatch, workdir, pg_src_dsn, pg_dst_dsn):
    """融合作业：/jobs/{name}/run 跑 join；type=join；预检放行。"""
    from syncguard.db import Db
    from webapp import api_v1

    jobs_dir = _make_join_job(workdir, pg_src_dsn, pg_dst_dsn)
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
    tgt = Db(pg_dst_dsn)
    try:
        assert tgt.scalar("SELECT COUNT(*) FROM t_join") == 1
    finally:
        tgt.close()


# ---------------- v1.15：用户作业目录 / 新建作业 ----------------
def test_jobs_start_empty_when_user_jobs_dir_empty(client, monkeypatch, workdir):
    """用户作业目录为空：/jobs 返回空列表，默认作业接口给明确提示，不再回退演示作业。"""
    from webapp import api_tasks, api_v1

    empty = os.path.join(workdir, "empty_jobs")
    os.makedirs(empty, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", empty)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", empty)
    monkeypatch.delenv("SYNCGUARD_JOB", raising=False)

    _login(client)
    r = client.get("/api/v1/jobs")
    assert r.status_code == 200 and r.json()["items"] == []

    r = client.get("/api/v1/runs")
    assert r.status_code == 200 and r.json()["items"] == []

    r = client.get("/api/v1/quality")
    assert r.status_code == 422 and "还没有同步作业" in r.json()["error"]


def test_create_job_writes_user_job_and_validates(client, monkeypatch, workdir):
    """新建作业：校验入参 → 写入用户作业目录 → 可被 load_job 读取 → 删除只删配置。"""
    from syncguard.config import load_job
    from webapp import api_tasks, api_v1

    jobs_dir = os.path.join(workdir, "user_jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    payload = {
        "name": "my_visit_sync",
        "description": "我的门诊诊断同步",
        "source_connection": "demo_pg_src",
        "source_table": "public.src_visit_diag",
        "target_connection": "demo_pg_dst",
        "target_table": "public.dwd_visit_diag",
        "key": ["visit_id", "diag_seq"],
        "columns": ["row_id", "visit_id", "diag_seq", "amount"],
        "write_mode": "upsert",
        "shard_column": "row_id",
        "shard_size": 1000,
    }
    r = client.post("/api/v1/jobs", json=payload, headers=h)
    assert r.status_code == 201, r.text
    job = r.json()["job"]
    assert job["id"] == "my_visit_sync" and job["type"] == "sync"
    assert job["source_table"] == "src_visit_diag"      # public. 前缀去掉
    assert job["target_table"] == "dwd_visit_diag"
    assert job["source_connection"] == "demo_pg_src"
    assert job["target_connection"] == "demo_pg_dst"
    assert job["write_mode"] == "upsert" and job["field_count"] == 4

    yaml_path = os.path.join(jobs_dir, "my_visit_sync.yaml")
    assert os.path.isfile(yaml_path)
    cfg = load_job(yaml_path)
    assert cfg.key == ["visit_id", "diag_seq"]
    assert cfg.shard_column == "row_id" and cfg.shard_size == 1000
    assert cfg.write_mode == "upsert" and cfg.unique_key is True and cfg.tech_columns is True

    # 用户作业目录为空时，列表里只有自己新建的作业
    r = client.get("/api/v1/jobs")
    assert [j["id"] for j in r.json()["items"]] == ["my_visit_sync"]

    # 重名 409
    assert client.post("/api/v1/jobs", json=payload, headers=h).status_code == 409

    # 非法入参 422
    bad = [
        {**payload, "name": "bad name!"},
        {**payload, "name": "x_conn", "source_connection": "no_such_conn"},
        {**payload, "name": "x_cols", "columns": []},
        {**payload, "name": "x_key", "key": ["visit_id"], "columns": ["row_id", "amount"]},
        {**payload, "name": "x_mode", "write_mode": "merge"},
        {**payload, "name": "x_shard", "shard_column": "diag_name"},
        {**payload, "name": "x_size", "shard_size": 0},
        {**payload, "name": "x_table", "source_table": "public.src;drop"},
    ]
    for body in bad:
        assert client.post("/api/v1/jobs", json=body, headers=h).status_code == 422, body

    # 追加写入落成引擎的 insert（unique_key=false）
    r = client.post("/api/v1/jobs",
                    json={**payload, "name": "my_append", "write_mode": "insert"}, headers=h)
    assert r.status_code == 201, r.text
    cfg2 = load_job(os.path.join(jobs_dir, "my_append.yaml"))
    assert cfg2.write_mode == "insert" and cfg2.unique_key is False

    # 删除只删配置
    r = client.delete("/api/v1/jobs/my_visit_sync", headers=h)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert not os.path.exists(yaml_path)
    assert client.delete("/api/v1/jobs/my_visit_sync", headers=h).status_code == 404
    assert [j["id"] for j in client.get("/api/v1/jobs").json()["items"]] == ["my_append"]


def test_create_and_delete_job_require_operator(client, workdir, monkeypatch):
    from webapp import api_tasks, api_v1

    jobs_dir = os.path.join(workdir, "ro_jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)

    _login(client, "v_ro", "secret123", "viewer")
    h = {"X-CSRF-Token": _csrf(client)}
    assert client.post("/api/v1/jobs", json={"name": "nope"}, headers=h).status_code == 403
    assert client.delete("/api/v1/jobs/nope", headers=h).status_code == 403


def test_connection_tables_and_columns_api(client, pg_src_dsn, schema, monkeypatch):
    """新建作业用的表清单 / 字段清单接口。"""
    from syncguard.db import Db

    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}
    # 连接档案不允许存密码：DSN 里带密码时（CI）拆出来走 PGPASSWORD
    clean_dsn, password = _split_dsn_password(pg_src_dsn)
    if password:
        monkeypatch.setenv("PGPASSWORD", password)
    db = Db(pg_src_dsn)
    try:
        db.execute("CREATE TABLE t_demo (id INTEGER PRIMARY KEY, name TEXT)")
    finally:
        db.close()
    r = client.post("/api/v1/connections", json={"name": "ui_src", "dsn": clean_dsn}, headers=h)
    assert r.status_code == 201, r.text

    r = client.get("/api/v1/connections/ui_src/tables")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    hit = [t for t in items if t["display"] == f"{schema}.t_demo"]
    assert hit and hit[0]["kind"] == "table"

    r = client.get("/api/v1/connections/ui_src/columns", params={"table": f"{schema}.t_demo"})
    assert r.status_code == 200, r.text
    assert r.json()["table"] == f"{schema}.t_demo"
    assert [c["name"] for c in r.json()["columns"]] == ["id", "name"]

    assert client.get("/api/v1/connections/ui_src/columns").status_code == 422
    assert client.get("/api/v1/connections/nope_conn/tables").status_code == 422

    # 新建作业：分片列必须是整数列（name 是 text → 422；id 是 integer → 201）
    payload = {
        "name": "t_demo_sync",
        "source_connection": "ui_src", "source_table": f"{schema}.t_demo",
        "target_connection": "ui_src", "target_table": f"{schema}.t_demo_copy",
        "key": ["id"], "columns": ["id", "name"], "write_mode": "upsert",
        "shard_column": "name", "shard_size": 100,
    }
    r = client.post("/api/v1/jobs", json=payload, headers=h)
    assert r.status_code == 422 and "整数列" in r.json()["error"], r.text
    r = client.post("/api/v1/jobs", json={**payload, "shard_column": "id"}, headers=h)
    assert r.status_code == 201, r.text


def test_new_job_init_preflight_run(client, monkeypatch, make_job, pg_dst_dsn):
    """新建的用户作业可以走通 初始化 → 预检 → 运行。"""
    from syncguard.config import load_job
    from syncguard.db import Db
    from webapp import api_tasks, api_v1

    cfg = make_job(name="ui_created", rows=60, shard_size=30, page_size=30)
    jobs_dir = _publish_job(cfg, os.path.join(os.path.dirname(cfg.path), "user_jobs"))
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)

    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/jobs/ui_created/init", headers=h)
    assert r.status_code == 200 and r.json()["ok"] is True, r.text

    from syncguard.simulator import generate
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, 60)
    src.close()

    r = client.post("/api/v1/jobs/ui_created/preflight", headers=h)
    assert r.status_code == 200 and r.json()["passed"] is True, r.text

    r = client.post("/api/v1/jobs/ui_created/run", headers=h)
    assert r.status_code == 200, r.text
    stats = r.json()["stats"]
    assert stats["written"] == 60

    tgt = Db(pg_dst_dsn)
    try:
        assert tgt.scalar("SELECT COUNT(*) FROM dwd_visit_diag") == 60
    finally:
        tgt.close()
    assert load_job(cfg.path).target_table == "dwd_visit_diag"


# ---------------- v1.16：主键识别 + 作业编辑 ----------------
def test_columns_returns_detected_keys(client, pg_src_dsn, schema, monkeypatch):
    """字段接口顺带识别主键 / 唯一索引（新建作业时自动带出主键）。"""
    from syncguard.db import Db

    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}
    clean_dsn, password = _split_dsn_password(pg_src_dsn)
    if password:
        monkeypatch.setenv("PGPASSWORD", password)
    db = Db(pg_src_dsn)
    try:
        db.execute("CREATE TABLE t_keys (id INTEGER PRIMARY KEY, code TEXT, name TEXT)")
        db.execute("CREATE UNIQUE INDEX ux_t_keys_code ON t_keys(code)")
    finally:
        db.close()
    r = client.post("/api/v1/connections", json={"name": "keys_src", "dsn": clean_dsn}, headers=h)
    assert r.status_code == 201, r.text
    body = client.get("/api/v1/connections/keys_src/columns",
                      params={"table": f"{schema}.t_keys"}).json()
    assert body["primary_key"] == ["id"]
    assert body["unique_keys"] == [["code"]]
    assert [c["name"] for c in body["columns"]] == ["id", "code", "name"]


def test_job_detail_and_update(client, monkeypatch, workdir):
    """GET /jobs/{name} 取详情；PUT /jobs/{name} 改配置（手写的 quality 规则保留）。"""
    from syncguard.config import load_job
    from webapp import api_tasks, api_v1

    jobs_dir = os.path.join(workdir, "edit_jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    payload = {
        "name": "edit_me", "description": "改之前",
        "source_connection": "demo_pg_src", "source_table": "src_visit_diag",
        "target_connection": "demo_pg_dst", "target_table": "dwd_visit_diag",
        "key": ["visit_id", "diag_seq"], "columns": ["row_id", "visit_id", "diag_seq", "amount"],
        "write_mode": "upsert", "shard_column": "row_id", "shard_size": 1000,
    }
    r = client.post("/api/v1/jobs", json=payload, headers=h)
    assert r.status_code == 201, r.text

    # 手写一条 quality 规则：PUT 之后必须还在
    yaml_path = os.path.join(jobs_dir, "edit_me.yaml")
    with open(yaml_path, "a", encoding="utf-8") as f:
        f.write("\nquality:\n  rules:\n    - id: pk_unique\n      type: unique\n"
                "      columns: [visit_id, diag_seq]\n      severity: fail\n")

    r = client.get("/api/v1/jobs/edit_me")
    assert r.status_code == 200, r.text
    assert r.json()["job"] == {
        "name": "edit_me", "description": "改之前", "type": "sync",
        "source_connection": "demo_pg_src", "source_table": "src_visit_diag",
        "target_connection": "demo_pg_dst", "target_table": "dwd_visit_diag",
        "key": ["visit_id", "diag_seq"],
        "columns": ["row_id", "visit_id", "diag_seq", "amount"],
        "shard_column": "row_id", "shard_size": 1000, "write_mode": "upsert",
    }

    updated = {**payload, "description": "改之后",
               "columns": ["row_id", "visit_id", "diag_seq", "amount", "gender"],
               "write_mode": "insert", "shard_size": 2000}
    r = client.put("/api/v1/jobs/edit_me", json=updated, headers=h)
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert job["description"] == "改之后" and job["field_count"] == 5 and job["write_mode"] == "insert"

    cfg = load_job(yaml_path)
    assert cfg.columns[-1] == "gender" and cfg.write_mode == "insert" and cfg.unique_key is False
    assert cfg.shard_size == 2000
    assert cfg.quality_rules and cfg.quality_rules[0]["id"] == "pk_unique"   # 手写内容保留

    # 校验失败 → 422，原文件不被改坏
    r = client.put("/api/v1/jobs/edit_me",
                   json={**updated, "key": ["visit_id"], "columns": ["row_id"]}, headers=h)
    assert r.status_code == 422
    assert load_job(yaml_path).columns == ["row_id", "visit_id", "diag_seq", "amount", "gender"]

    assert client.get("/api/v1/jobs/nope").status_code == 404
    assert client.put("/api/v1/jobs/nope", json=updated, headers=h).status_code == 404


def test_job_detail_and_update_non_sync_and_viewer(client, monkeypatch, workdir):
    """映射 / 指标作业不能编辑；viewer 不能 PUT。"""
    from webapp import api_tasks, api_v1

    jobs_dir = os.path.join(workdir, "ro_edit")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    with open(os.path.join(jobs_dir, "map_x.yaml"), "w", encoding="utf-8") as f:
        f.write("name: map_x\nsource: {table: src_visit_diag}\ntarget: {table: t_map}\n"
                "fields:\n  - {target: a, source: b}\n")
    with open(os.path.join(jobs_dir, "sync_x.yaml"), "w", encoding="utf-8") as f:
        f.write("name: sync_x\nsource: {connection: demo_pg_src, table: src_visit_diag}\n"
                "target: {connection: demo_pg_dst, table: dwd_visit_diag}\nkey: [visit_id]\ncolumns: [visit_id]\n")

    _login(client)
    r = client.get("/api/v1/jobs/map_x")
    assert r.status_code == 422 and "只有同步作业" in r.json()["error"]
    r = client.put("/api/v1/jobs/map_x", json={"name": "map_x"},
                   headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 422

    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
    _login(client, "v_edit", "secret123", "viewer")
    r = client.put("/api/v1/jobs/sync_x", json={"name": "sync_x"},
                   headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403


# ---------------- v1.17：失败批次收尾 + 卡死「运行中」自愈 ----------------
def test_failed_run_marks_batch_failed(make_job):
    """运行异常时批次要落到 failed（不能一直显示「运行中」）。"""
    from syncguard import control, engine
    from syncguard.db import Db
    from syncguard.simulator import generate

    cfg = make_job(name="fail_mark", rows=100, shard_size=50, page_size=50)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, 100)
    src.close()
    tgt = Db(cfg.target_dsn)
    tgt.execute("DROP INDEX IF EXISTS ux_dwd_visit_diag_bk")   # 去掉唯一索引 → upsert 的 ON CONFLICT 会报错
    tgt.close()

    with pytest.raises(Exception):
        engine.run(cfg, log=lambda *a, **k: None)

    tgt = Db(cfg.target_dsn)
    try:
        batch = control.latest_batch(tgt, "fail_mark")
        assert batch["status"] == "failed"
        assert batch["finished_at"] is not None
        assert batch["note"] and ("ON CONFLICT" in batch["note"] or "唯一" in batch["note"])
        shards = control.list_shards(tgt, batch["batch_id"])
        assert shards and all(s["status"] == "failed" for s in shards)
        assert any(s["error"] for s in shards)
        events = [a["event"] for a in control.read_audit(tgt, batch["batch_id"])]
        assert "BATCH_FAILED" in events
    finally:
        tgt.close()


def test_list_runs_heals_stale_running(client, make_job):
    """超过 15 分钟还停在 running、又没有活动任务的批次，查 /runs 时自动标 failed；新的 running 不动。"""
    from syncguard import control, engine
    from syncguard.db import Db

    cfg = make_job(name="stale_run", rows=10, shard_size=5, page_size=5)
    engine.init_all(cfg, force=True)
    tgt = Db(cfg.target_dsn)
    try:
        control.ensure_control(tgt)
        old_id = control.create_batch(tgt, "stale_run", [{"shard_no": 1, "lo": 1, "hi": 5}], {})
        tgt.execute("UPDATE ctl_batch SET started_at = now() - interval '2 hours' WHERE batch_id=?", (old_id,))
        new_id = control.create_batch(tgt, "stale_run", [{"shard_no": 1, "lo": 1, "hi": 5}], {})
    finally:
        tgt.close()

    _login(client)
    r = client.get("/api/v1/runs")
    assert r.status_code == 200
    items = {it["batch_id"]: it for it in r.json()["items"]}
    assert items[old_id]["status"] == "failed"
    assert items[new_id]["status"] == "running"

    tgt = Db(cfg.target_dsn)
    try:
        assert control.get_batch(tgt, old_id)["status"] == "failed"
        assert control.get_batch(tgt, new_id)["status"] == "running"
        events = [a["event"] for a in control.read_audit(tgt, old_id)]
        assert "BATCH_FAILED" in events
    finally:
        tgt.close()


# ---------------- v1.18：标准表目录 + 拖拽映射设计器接口 ----------------
def _write_std_catalog():
    from syncguard import stdtables as st

    doc = {
        "imported_at": "2026-12-25 10:00:00",
        "sources": [{"file": "demo.txt", "kind": "hexin", "name": "演示目录", "tables": 1, "fields": 3}],
        "tables": [{
            "table": "ods_demo_visit", "title": "门急诊诊疗信息", "section": "", "doc_table": "",
            "kind": "hexin", "source": "演示目录",
            "pk": ["organiz_code", "adm_no"],
            "fields": [
                {"code": "organiz_code", "name": "机构编码", "raw_type": "字符型", "raw_len": "18",
                 "pg_type": "varchar(18)", "map_type": "text", "required": True, "pk": True,
                 "note": "", "values": ""},
                {"code": "adm_no", "name": "就诊流水号", "raw_type": "字符型", "raw_len": "256",
                 "pg_type": "varchar(256)", "map_type": "text", "required": True, "pk": True,
                 "note": "", "values": ""},
                {"code": "patient_name", "name": "患者姓名", "raw_type": "字符型", "raw_len": "200",
                 "pg_type": "varchar(200)", "map_type": "text", "required": True, "pk": False,
                 "note": "需要采用SM4国密算法进行加密", "values": ""},
                {"code": "reg_fee", "name": "挂号费/医事服务费", "raw_type": "数值型", "raw_len": "12,2",
                 "pg_type": "numeric(12,2)", "map_type": "numeric(12,2)", "required": True, "pk": False,
                 "note": "", "values": ""},
            ],
        }],
    }
    st.save_catalog(doc)
    return doc


def test_std_tables_api_and_auto_match(client):
    _write_std_catalog()
    _login(client)

    r = client.get("/api/v1/std-tables")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["imported_at"] == "2026-12-25 10:00:00"
    it = body["items"][0]
    assert it["table"] == "ods_demo_visit" and it["field_count"] == 4
    assert it["pk"] == ["organiz_code", "adm_no"] and it["required_count"] == 4

    r = client.get("/api/v1/std-tables/ods_demo_visit")
    assert r.status_code == 200, r.text
    assert [f["code"] for f in r.json()["fields"]] == [
        "organiz_code", "adm_no", "patient_name", "reg_fee"]
    assert r.json()["fields"][3]["map_type"] == "numeric(12,2)"
    assert client.get("/api/v1/std-tables/nope").status_code == 404

    src = [{"name": "org_code", "type": "character varying"},
           {"name": "adm_no", "type": "character varying"},
           {"name": "patient_name", "type": "character varying"},
           {"name": "reg_fee", "type": "numeric"},
           {"name": "unrelated_col", "type": "text"}]
    tgt = [{"code": "organiz_code", "name": "机构编码", "map_type": "text"},
           {"code": "adm_no", "name": "就诊流水号", "map_type": "text"},
           {"code": "patient_name", "name": "患者姓名", "map_type": "text"},
           {"code": "reg_fee", "name": "挂号费/医事服务费", "map_type": "numeric(12,2)"}]
    r = client.post("/api/v1/mappings/auto-match",
                    json={"source_fields": src, "target_fields": tgt},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 200, r.text
    items = {x["target"]: x["candidates"] for x in r.json()["items"]}
    assert items["adm_no"][0]["source"] == "adm_no" and items["adm_no"][0]["score"] == 1.0
    assert items["patient_name"][0]["source"] == "patient_name"
    assert items["reg_fee"][0]["source"] == "reg_fee"
    assert items["organiz_code"][0]["source"] == "org_code"       # 改名映射靠相似度
    assert all(c["source"] != "unrelated_col" for c in items["adm_no"])


def test_create_and_update_mapping_from_designer(client, monkeypatch, workdir):
    """拖拽设计器保存：POST /mappings 建 YAML → mp.load_mapping 可读 → PUT 可改。"""
    from syncguard import mapping as mp
    from webapp import api_tasks, api_v1

    jobs_dir = os.path.join(workdir, "map_jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    payload = {
        "name": "visit_to_std",
        "description": "门诊诊断 → 标准门诊信息",
        "source": {"connection": "demo_pg_src", "table": "public.src_visit_diag"},
        "target": {"connection": "demo_pg_dst", "table": "public.ods_demo_visit"},
        "key": ["adm_no"],
        "shard": {"column": "row_id", "size": 2000},
        "fields": [
            {"target": "adm_no", "source": "visit_id", "type": "text", "not_null": True},
            {"target": "patient_name", "source": "patient_key", "type": "text"},
            {"target": "reg_fee", "source": "amount", "type": "numeric(12,2)", "cast": True},
            {"target": "src_system", "const": "outpatient", "type": "text"},
        ],
    }
    r = client.post("/api/v1/mappings", json=payload, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()["mapping"]
    assert body["name"] == "visit_to_std"
    assert body["source_connection"] == "demo_pg_src" and body["target_connection"] == "demo_pg_dst"
    assert body["source_table"] == "src_visit_diag"       # public. 前缀去掉
    assert body["target_table"] == "ods_demo_visit"
    assert body["shard_size"] == 2000
    kinds = {f["target"]: f["kind"] for f in body["fields"]}
    assert kinds == {"adm_no": "source", "patient_name": "source", "reg_fee": "source", "src_system": "const"}

    path = os.path.join(jobs_dir, "visit_to_std.yaml")
    spec = mp.load_mapping(path)
    assert spec.key == ["adm_no"] and len(spec.fields) == 4

    # 同名 409
    assert client.post("/api/v1/mappings", json=payload, headers=h).status_code == 409

    # 主键不在目标字段里 → 422
    bad = {**payload, "name": "bad_map", "key": ["no_such_col"]}
    assert client.post("/api/v1/mappings", json=bad, headers=h).status_code == 422
    # 类型不在允许范围 → 422
    bad2 = {**payload, "name": "bad_map2",
            "fields": [{**payload["fields"][0], "type": "double precision"}]}
    assert client.post("/api/v1/mappings", json=bad2, headers=h).status_code == 422

    # 分片列不是整数列 → 422（visit_id 是 text）；row_id 不受影响
    monkeypatch.setattr(api_v1, "_shard_type_problem",
                        lambda conn, table, col: "" if col == "row_id"
                        else f"分片列必须是整数列（例如 row_id）：{col} 的类型是 text")
    bad3 = {**payload, "name": "bad_map3", "shard": {"column": "visit_id", "size": 2000}}
    r = client.post("/api/v1/mappings", json=bad3, headers=h)
    assert r.status_code == 422 and "分片列" in r.text

    # GET /mapping?job= 能读回（带连接名）
    r = client.get("/api/v1/mapping?job=visit_to_std")
    assert r.status_code == 200, r.text
    assert r.json()["source_connection"] == "demo_pg_src"
    assert r.json()["fields"][3]["const"] == "outpatient"

    # PUT 修改
    upd = {**payload, "description": "改过", "fields": payload["fields"] + [
        {"target": "dept_code", "source": "dept_code", "type": "text"}]}
    r = client.put("/api/v1/mappings/visit_to_std", json=upd, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["mapping"]["description"] == "改过"
    assert len(mp.load_mapping(path).fields) == 5
    assert client.put("/api/v1/mappings/nope", json=upd, headers=h).status_code == 404


def test_mapping_create_requires_operator(client, monkeypatch, workdir):
    from webapp import api_tasks, api_v1

    jobs_dir = os.path.join(workdir, "map_ro")
    os.makedirs(jobs_dir, exist_ok=True)
    monkeypatch.setattr(api_v1, "JOBS_DIR", jobs_dir)
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    _login(client, "v_map", "secret123", "viewer")
    h = {"X-CSRF-Token": _csrf(client)}
    assert client.post("/api/v1/mappings", json={"name": "x"}, headers=h).status_code == 403


# ---------------- v1.19：网页上传规则表 → 标准表目录 ----------------
def test_std_tables_upload_import(client):
    """上传规则表：CSV / txt 文本导出 → 并入标准表目录；错类型 / 认不出 → 422。"""
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    csv_text = ("表名,字段名,数据项,类型,长度,必填,主键,说明\n"
                "ods_my_visit,org_code,机构编码,字符型,18,是,Y,机构唯一标识\n"
                "ods_my_visit,adm_no,就诊流水号,字符型,64,是,Y,就诊流水号\n"
                "ods_my_visit,patient_name,患者姓名,字符型,100,是,,需要加密\n")
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("my_rules.csv", csv_text.encode("utf-8"), "text/csv")}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == [{"table": "ods_my_visit", "title": "ods_my_visit", "field_count": 3}]
    t = client.get("/api/v1/std-tables/ods_my_visit").json()
    assert [f["code"] for f in t["fields"]] == ["org_code", "adm_no", "patient_name"]
    assert t["pk"] == ["org_code", "adm_no"]
    assert t["fields"][0]["required"] is True and t["fields"][2]["note"] == "需要加密"
    assert t["fields"][0]["pg_type"] == "varchar(18)" and t["fields"][0]["map_type"] == "text"

    # txt 文本导出（采集目录 dump 格式：表名 + [[TABLE]] + 管道表）
    dump = ("表名：t_demo_upload\n\n[[TABLE 1 rows=3]]\n"
            "| 序号 | 数据项名称 | 数据项代码 | 数据类型 | 长度 | 是否必填 | 主键 | 说明 | 值域定义 |\n"
            "| 1 | 机构编码 | org_code | 字符型 | 18 | 是 | Y | 机构编码 | |\n"
            "| 2 | 就诊流水号 | adm_no | 字符型 | 64 | 是 | Y | 就诊流水号 | |\n")
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("hexin_dump.txt", dump.encode("utf-8"), "text/plain")}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["imported"][0]["table"] == "t_demo_upload"
    t2 = client.get("/api/v1/std-tables/t_demo_upload").json()
    assert t2["pk"] == ["org_code", "adm_no"] and len(t2["fields"]) == 2

    # 类型不支持 / 认不出的 CSV → 422
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")}, headers=h)
    assert r.status_code == 422 and "不支持的文件类型" in r.json()["error"]
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("bad.csv", b"a,b,c\n1,2,3\n", "text/csv")}, headers=h)
    assert r.status_code == 422 and "没识别到字段表格" in r.json()["error"]

    # viewer 不能导入
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
    _login(client, "v_up", "secret123", "viewer")
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("my_rules.csv", csv_text.encode("utf-8"), "text/csv")},
                    headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403


def test_rule_table_files_folder_and_delete(client):
    """导入→rule_tables/ 存归一化 CSV（files 列表）→ 删文件摘表；手动删文件也自动失效。"""
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}
    csv_text = "表名,字段名,数据项,类型,长度,必填,主键\nods_f1,id,编号,字符型,10,是,Y\n"
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("my_table.csv", csv_text.encode("utf-8"), "text/csv")}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rule_file"] == "my_table.csv"

    summ = client.get("/api/v1/std-tables").json()
    assert summ["dir"].endswith("rule_tables")
    assert [f["file"] for f in summ["files"]] == ["my_table.csv"]
    f0 = summ["files"][0]
    assert f0["tables"] == 1 and f0["fields"] == 1 and f0["original"] == "my_table.csv"

    r = client.delete("/api/v1/std-tables/files/my_table.csv", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["removed_tables"] == ["ods_f1"]
    summ = client.get("/api/v1/std-tables").json()
    assert summ["files"] == [] and [i["table"] for i in summ["items"]] == []
    assert client.delete("/api/v1/std-tables/files/my_table.csv", headers=h).status_code == 404

    # 手动删文件夹里的文件（不走接口）→ 表自动失效
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("second.csv", csv_text.replace("ods_f1", "ods_f2").encode("utf-8"), "text/csv")},
                    headers=h)
    assert r.status_code == 200, r.text
    assert "ods_f2" in [i["table"] for i in client.get("/api/v1/std-tables").json()["items"]]
    from syncguard import stdtables as st
    os.remove(os.path.join(st.rule_tables_dir(), "second.csv"))
    assert "ods_f2" not in [i["table"] for i in client.get("/api/v1/std-tables").json()["items"]]


def test_studio_layout_get_put(client):
    """工作台布局：GET 默认空 → PUT 存 flows / positions（浅合并）→ 空名字 / null 恢复；非法 body 422；viewer 403。"""
    _login(client)
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.get("/api/v1/studio")
    assert r.status_code == 200, r.text
    assert r.json() == {"flows": {}, "positions": {}, "customFlows": []}

    r = client.put("/api/v1/studio", headers=h,
                   json={"flows": {"wf:src_visit_diag": "我的工作流"},
                         "positions": {"a": {"x": 10, "y": 20}}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["flows"]["wf:src_visit_diag"] == "我的工作流"
    assert body["positions"]["a"] == {"x": 10, "y": 20}

    # 浅合并：再改另一个，不影响之前存的
    r = client.put("/api/v1/studio", headers=h, json={"flows": {"wf:x": "另一个"}})
    assert r.json()["flows"]["wf:src_visit_diag"] == "我的工作流"
    assert r.json()["positions"]["a"] == {"x": 10, "y": 20}

    # 空名字 = 恢复默认名字；positions 传 null = 恢复自动布局
    r = client.put("/api/v1/studio", headers=h,
                   json={"flows": {"wf:src_visit_diag": ""}, "positions": {"a": None}})
    assert "wf:src_visit_diag" not in r.json()["flows"]
    assert "a" not in r.json()["positions"]

    assert client.put("/api/v1/studio", headers=h, json={"flows": []}).status_code == 422
    assert client.put("/api/v1/studio", headers=h, json={"positions": []}).status_code == 422

    # 自建工作流 customFlows：[{id, name, jobs}]
    r = client.put("/api/v1/studio", headers=h, json={"customFlows": [
        {"id": "wf:custom:abc", "name": "自建工作流", "jobs": ["a", "b"]}]})
    assert r.status_code == 200, r.text
    assert r.json()["customFlows"] == [{"id": "wf:custom:abc", "name": "自建工作流", "jobs": ["a", "b"]}]
    assert client.put("/api/v1/studio", headers=h, json={"customFlows": {}}).status_code == 422

    _login(client, "v_studio", "secret123", "viewer")
    assert client.put("/api/v1/studio", headers={"X-CSRF-Token": _csrf(client)},
                      json={"flows": {}}).status_code == 403
