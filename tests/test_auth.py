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
    monkeypatch.setenv("SYNCGUARD_JOB", os.path.join(PROJECT, "examples", "jobs", "outpatient_diag_pg.yaml"))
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
    auth.create_user("alice", "secret123", "viewer")     # verify_session 回查本地账号文件
    tok = auth.sign_session("alice", "viewer", ttl=60)
    assert auth.verify_session(tok)["username"] == "alice"
    body, sig = tok.rsplit(".", 1)
    assert auth.verify_session(body + ".AAAA") is None
    assert auth.verify_session(auth.sign_session("alice", "viewer", ttl=-1)) is None
    assert auth.verify_session(None) is None


def test_session_follows_db_active_and_role(home):
    """停用 → 会话立即失效；改角色 → 以库里为准（v1.9.0）。"""
    auth.create_user("alice", "secret123", "viewer")
    tok = auth.sign_session("alice", "viewer", ttl=60)
    assert auth.verify_session(tok)["role"] == "viewer"
    auth.set_role("alice", "operator")
    assert auth.verify_session(tok)["role"] == "operator"
    auth.set_active("alice", False)
    assert auth.verify_session(tok) is None
    auth.set_active("alice", True)
    assert auth.verify_session(tok)["role"] == "operator"
    assert auth.verify_session(auth.sign_session("nobody", "admin", ttl=60)) is None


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


def test_root_goes_to_spa(client):
    r = client.get("/")
    assert r.status_code == 307 and r.headers["location"] == "/app/"


def test_app_without_slash_redirects(client):
    r = client.get("/app")
    assert r.status_code == 307 and r.headers["location"] == "/app/"


def test_api_returns_401_without_session(client):
    r = client.get("/api/v1/runs")
    assert r.status_code == 401
    assert r.json()["login"] == "/app/login"


def test_protected_page_redirects_to_spa_login(client):
    r = client.get("/no-such-page")
    assert r.status_code == 303
    assert r.headers["location"].startswith("/app/login")


def test_healthz_is_public(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_legacy_pages_removed(client):
    """旧 Jinja 页面已删除：登录后访问也必须是 404，不能悄悄回落到 200。"""
    auth.create_user("frank", "secret123", "operator")
    r = client.post("/api/v1/auth/login", json={"username": "frank", "password": "secret123"})
    assert r.status_code == 200
    for path in ("/standards", "/quality", "/catalog", "/catalog/public/t", "/batch/x"):
        assert client.get(path).status_code == 404, path
