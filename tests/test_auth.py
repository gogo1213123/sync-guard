"""账号与登录测试（含 Web 登录流程）。"""
import importlib
import os
import shutil
import time
import uuid

import pytest

from syncguard import auth

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "auth")


@pytest.fixture()
def home(monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    monkeypatch.setenv("SYNCGUARD_JOB", os.path.join(PROJECT, "jobs", "outpatient_diag.yaml"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


# ---------------- 单元 ----------------

def test_hash_and_verify(home):
    h = auth.hash_password("secret123")
    assert h.startswith("pbkdf2_sha256$")
    assert auth.verify_password("secret123", h)
    assert not auth.verify_password("secret124", h)
    assert not auth.verify_password("secret123", "garbage")


def test_short_password_rejected(home):
    with pytest.raises(auth.AuthError):
        auth.hash_password("123")


def test_create_user_and_duplicate(home):
    auth.create_user("alice", "secret123", "viewer")
    assert [u["username"] for u in auth.list_users()] == ["alice"]
    with pytest.raises(auth.AuthError):
        auth.create_user("alice", "secret123", "viewer")
    with pytest.raises(auth.AuthError):
        auth.create_user("bob", "secret123", "root")


def test_disable_blocks_login(home):
    auth.create_user("bob", "secret123", "operator")
    assert auth.verify_login("bob", "secret123")
    auth.set_active("bob", False)
    assert auth.verify_login("bob", "secret123") is None
    auth.set_active("bob", True)
    assert auth.verify_login("bob", "secret123")


def test_session_tamper_and_expiry(home):
    tok = auth.sign_session("alice", "viewer", ttl=60)
    assert auth.verify_session(tok)["username"] == "alice"
    body, sig = tok.rsplit(".", 1)
    assert auth.verify_session(body + ".AAAA") is None
    assert auth.verify_session(auth.sign_session("alice", "viewer", ttl=-1)) is None
    assert auth.verify_session(None) is None


def test_role_ranking(home):
    assert auth.can("admin", "operator") and auth.can("operator", "viewer")
    assert not auth.can("viewer", "operator")


def test_bootstrap_creates_admin_once(home):
    pwd = auth.ensure_bootstrap()
    assert pwd and auth.verify_login("admin", pwd)
    assert auth.ensure_bootstrap() is None


# ---------------- Web ----------------

@pytest.fixture()
def client(home):
    tcm = pytest.importorskip("fastapi.testclient", reason="TestClient 不可用，跳过 Web 用例")
    pytest.importorskip("httpx")
    from webapp.app import app
    return tcm.TestClient(app, follow_redirects=False)


def test_guard_redirects_to_login(client):
    r = client.get("/")
    assert r.status_code == 303
    assert r.headers["location"].startswith("/login")


def test_api_returns_401_without_session(client):
    r = client.get("/api/batches")
    assert r.status_code == 401


def test_healthz_is_public(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_login_flow_and_logout(client):
    auth.create_user("carol", "secret123", "operator")
    bad = client.post("/login", data={"username": "carol", "password": "wrong", "next": "/"})
    assert bad.status_code == 401

    ok = client.post("/login", data={"username": "carol", "password": "secret123", "next": "/"})
    assert ok.status_code == 303
    assert auth.COOKIE_NAME in ok.cookies

    page = client.get("/")
    assert page.status_code == 200
    assert "carol" in page.text

    out = client.post("/logout")
    assert out.status_code == 303
    assert client.get("/").status_code == 303


def test_viewer_cannot_post_action(client):
    auth.create_user("dave", "secret123", "viewer")
    client.post("/login", data={"username": "dave", "password": "secret123", "next": "/"})
    r = client.post("/action/gen", data={"rows": 10, "seed": 1, "dirty": 0})
    assert r.status_code == 303
    assert "ok=0" in r.headers["location"]      # 被拒后回到首页并带错误提示

def test_dashboard_renders_on_empty_db(client, make_job, monkeypatch):
    """全新环境（表还没建）登录后首页必须能打开，并给出初始化引导。"""
    auth.create_user("erin", "secret123", "operator")
    client.post("/login", data={"username": "erin", "password": "secret123", "next": "/"})

    empty_job = make_job("empty_db", rows=10)      # SQLite 文件尚未创建
    monkeypatch.setenv("SYNCGUARD_JOB", empty_job.path)

    r = client.get("/")
    assert r.status_code == 200, r.text[:500]
    assert "还没有初始化" in r.text