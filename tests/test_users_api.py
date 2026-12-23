"""用户管理 API 测试（v1.6.0）。"""
import os
import shutil
import uuid

import pytest

from syncguard import auth

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "users_api")


@pytest.fixture()
def home(monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def client(home):
    pytest.importorskip("fastapi.testclient")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from webapp.app import app
    from webapp.api_users import router as api_users_router

    # supervisor 负责在 app.py 中 include_router；本子任务不修改共享文件。
    # 接线前测试时只在内存里临时挂载，接线后不会重复注册。
    mounted = any(
        getattr(route, "path", None) == "/api/v1/users"
        and "GET" in getattr(route, "methods", set())
        for route in app.routes
    )
    if not mounted:
        app.include_router(api_users_router)
    yield TestClient(app, follow_redirects=False)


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


def _headers(c):
    return {"X-CSRF-Token": c.cookies.get("sg_csrf") or ""}


def _find(c, username):
    r = c.get("/api/v1/users")
    assert r.status_code == 200, r.text
    return next((u for u in r.json()["items"] if u["username"] == username), None)


def test_auth_set_role(home):
    auth.create_user("alice", "secret123", "viewer")
    auth.set_role("alice", "operator")
    assert auth.list_users()[0]["role"] == "operator"
    with pytest.raises(auth.AuthError):
        auth.set_role("alice", "root")
    with pytest.raises(auth.AuthError):
        auth.set_role("nobody", "admin")


def test_admin_can_manage_users(client):
    _login(client, "admin", "secret123", "admin")
    h = _headers(client)

    r = client.get("/api/v1/users")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [u["username"] for u in items] == ["admin"]
    assert set(items[0]) == {"username", "role", "active", "created_at"}
    assert items[0]["role"] == "admin" and items[0]["active"] is True

    r = client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "alicepass1", "role": "viewer"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    assert user["username"] == "alice"
    assert user["role"] == "viewer"
    assert user["active"] is True
    assert user["created_at"]
    assert "pwd_hash" not in user
    assert auth.verify_login("alice", "alicepass1") == {
        "username": "alice",
        "role": "viewer",
    }

    r = client.post("/api/v1/users/alice/role", json={"role": "operator"}, headers=h)
    assert r.status_code == 200, r.text
    assert _find(client, "alice")["role"] == "operator"

    r = client.post(
        "/api/v1/users/alice/password",
        json={"password": "newpass123"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True}
    assert auth.verify_login("alice", "alicepass1") is None
    assert auth.verify_login("alice", "newpass123")["role"] == "operator"

    r = client.post("/api/v1/users/alice/active", json={"active": False}, headers=h)
    assert r.status_code == 200, r.text
    assert _find(client, "alice")["active"] is False
    assert auth.verify_login("alice", "newpass123") is None

    r = client.post("/api/v1/users/alice/active", json={"active": True}, headers=h)
    assert r.status_code == 200, r.text
    assert _find(client, "alice")["active"] is True


def test_viewer_is_forbidden(client):
    _login(client, "viewer1", "secret123", "viewer")
    h = _headers(client)

    assert client.get("/api/v1/users").status_code == 403
    r = client.post(
        "/api/v1/users",
        json={"username": "newbie", "password": "secret123", "role": "viewer"},
        headers=h,
    )
    assert r.status_code == 403
    r = client.post(
        "/api/v1/users/viewer1/password",
        json={"password": "newpass123"},
        headers=h,
    )
    assert r.status_code == 403


def test_writes_require_csrf(client):
    _login(client, "admin", "secret123", "admin")
    cases = [
        ("/api/v1/users", {"username": "no_csrf", "password": "secret123", "role": "viewer"}),
        ("/api/v1/users/admin/password", {"password": "secret123"}),
        ("/api/v1/users/admin/active", {"active": True}),
        ("/api/v1/users/admin/role", {"role": "admin"}),
    ]
    for path, payload in cases:
        r = client.post(path, json=payload)
        assert r.status_code == 403, (path, r.text)
        assert "CSRF" in r.json()["error"]
    assert _find(client, "no_csrf") is None


def test_cannot_disable_or_demote_self(client):
    _login(client, "admin", "secret123", "admin")
    _user("admin2", "secret123", "admin")
    h = _headers(client)

    r = client.post("/api/v1/users/admin/active", json={"active": False}, headers=h)
    assert r.status_code == 400, r.text
    assert "自己" in r.json()["error"]

    r = client.post("/api/v1/users/admin/role", json={"role": "viewer"}, headers=h)
    assert r.status_code == 400, r.text
    assert "自己" in r.json()["error"]


def test_last_enabled_admin_cannot_be_disabled_or_demoted(client):
    _login(client, "admin", "secret123", "admin")
    _user("admin2", "secret123", "admin")
    h = _headers(client)

    # 模拟并发下当前会话已失效但签名令牌仍在有效期内的情形：
    # 此时 admin2 是唯一启用的 admin，接口仍必须拦截最后一个 admin 被移除。
    auth.set_active("admin", False)
    r = client.post("/api/v1/users/admin2/active", json={"active": False}, headers=h)
    assert r.status_code == 400, r.text
    assert "最后一个" in r.json()["error"]

    r = client.post("/api/v1/users/admin2/role", json={"role": "viewer"}, headers=h)
    assert r.status_code == 400, r.text
    assert "最后一个" in r.json()["error"]

    row = next(u for u in auth.list_users() if u["username"] == "admin2")
    assert row["active"] == 1 and row["role"] == "admin"


def test_duplicate_username_and_short_password(client):
    _login(client, "admin", "secret123", "admin")
    h = _headers(client)

    body = {"username": "alice", "password": "secret123", "role": "viewer"}
    assert client.post("/api/v1/users", json=body, headers=h).status_code == 200

    r = client.post("/api/v1/users", json=body, headers=h)
    assert r.status_code == 409, r.text
    assert "已存在" in r.json()["error"]

    r = client.post(
        "/api/v1/users",
        json={"username": "bob", "password": "1234567", "role": "viewer"},
        headers=h,
    )
    assert r.status_code == 400, r.text
    assert "8" in r.json()["error"]

    r = client.post(
        "/api/v1/users/alice/password",
        json={"password": "1234567"},
        headers=h,
    )
    assert r.status_code == 400, r.text
    assert "8" in r.json()["error"]


def test_validation_and_missing_user(client):
    _login(client, "admin", "secret123", "admin")
    h = _headers(client)

    for username in ("a", "bad name", "中文", "a" * 33):
        r = client.post(
            "/api/v1/users",
            json={"username": username, "password": "secret123", "role": "viewer"},
            headers=h,
        )
        assert r.status_code == 400, (username, r.text)

    r = client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "secret123", "role": "root"},
        headers=h,
    )
    assert r.status_code == 400, r.text

    for path, payload in (
        ("/api/v1/users/nobody/password", {"password": "secret123"}),
        ("/api/v1/users/nobody/active", {"active": False}),
        ("/api/v1/users/nobody/role", {"role": "viewer"}),
    ):
        r = client.post(path, json=payload, headers=h)
        assert r.status_code == 404, (path, r.text)
        assert "用户不存在" in r.json()["error"]

    r = client.post(
        "/api/v1/users/admin/active",
        json={"active": "no"},
        headers=h,
    )
    assert r.status_code == 400, r.text
