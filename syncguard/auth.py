r"""账号与登录（v0.6.0，L2 小型团队版）。

设计取舍
--------
- 账号存 SYNCGUARD_HOME/app.db（SQLite），与目标库解耦；不塞进被同步的库。
- 密码用 PBKDF2-HMAC-SHA256（20 万轮 + 每用户随机盐），不引第三方库。
- 会话是 HMAC 签名的 cookie，服务端不存 session 表；密钥在 SYNCGUARD_HOME/session.key。
  v1.9.0 起 verify_session 每次回查 app.db：被停用 → 会话立即失效；角色被改 → 以库里为准。
- 不开放注册：只能由管理员用 `syncguard user add` 建号，符合"由我给出账号"的约定。
- CSRF 目前只靠 SameSite=Lax（跨站 POST 不带 cookie）；更强的一次性 token 留到后续版本。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time

from syncguard.connstore import home_dir

ROLES = ("viewer", "operator", "admin")
_ROLE_RANK = {"viewer": 1, "operator": 2, "admin": 3}
PBKDF2_ROUNDS = 200_000
COOKIE_NAME = "sg_session"


class AuthError(RuntimeError):
    pass


def app_db_path() -> str:
    return os.path.join(home_dir(), "app.db")


def _conn() -> sqlite3.Connection:
    os.makedirs(home_dir(), exist_ok=True)
    conn = sqlite3.connect(app_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS app_user (
               username   TEXT PRIMARY KEY,
               role       TEXT NOT NULL,
               pwd_hash   TEXT NOT NULL,
               active     INTEGER NOT NULL DEFAULT 1,
               created_at TEXT NOT NULL
           )"""
    )
    return conn


# ---------------- 密码 ----------------
def hash_password(password: str) -> str:
    if not password or len(password) < 6:
        raise AuthError("密码至少 6 位")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# ---------------- 用户 ----------------
def create_user(username: str, password: str, role: str = "viewer") -> None:
    username = (username or "").strip()
    if not username:
        raise AuthError("用户名不能为空")
    if role not in ROLES:
        raise AuthError(f"角色只能是 {'/'.join(ROLES)}")
    conn = _conn()
    try:
        conn.execute("INSERT INTO app_user(username, role, pwd_hash, active, created_at) VALUES (?,?,?,1,?)",
                     (username, role, hash_password(password), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
        conn.commit()
    except sqlite3.IntegrityError as e:
        raise AuthError(f"用户名已存在：{username}") from e
    finally:
        conn.close()


def list_users() -> list[dict]:
    conn = _conn()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT username, role, active, created_at FROM app_user ORDER BY username")]
    finally:
        conn.close()


def set_password(username: str, password: str) -> None:
    conn = _conn()
    try:
        cur = conn.execute("UPDATE app_user SET pwd_hash=? WHERE username=?",
                           (hash_password(password), username))
        conn.commit()
        if cur.rowcount == 0:
            raise AuthError(f"用户不存在：{username}")
    finally:
        conn.close()


def set_active(username: str, active: bool) -> None:
    conn = _conn()
    try:
        cur = conn.execute("UPDATE app_user SET active=? WHERE username=?",
                           (1 if active else 0, username))
        conn.commit()
        if cur.rowcount == 0:
            raise AuthError(f"用户不存在：{username}")
    finally:
        conn.close()


def set_role(username: str, role: str) -> None:
    if role not in ROLES:
        raise AuthError(f"角色只能是 {'/'.join(ROLES)}")
    conn = _conn()
    try:
        cur = conn.execute("UPDATE app_user SET role=? WHERE username=?", (role, username))
        conn.commit()
        if cur.rowcount == 0:
            raise AuthError(f"用户不存在：{username}")
    finally:
        conn.close()


def verify_login(username: str, password: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM app_user WHERE username=?", (username,)).fetchone()
    finally:
        conn.close()
    if not row or not row["active"]:
        return None
    if not verify_password(password, row["pwd_hash"]):
        return None
    return {"username": row["username"], "role": row["role"]}


def ensure_bootstrap() -> str | None:
    """首次运行时建一个 admin，返回随机初始密码（只这一次）；已有人则返回 None。"""
    conn = _conn()
    try:
        n = conn.execute("SELECT COUNT(*) FROM app_user").fetchone()[0]
    finally:
        conn.close()
    if n:
        return None
    pwd = secrets.token_urlsafe(9)
    create_user("admin", pwd, "admin")
    return pwd


# ---------------- 会话 ----------------
def _secret() -> bytes:
    path = os.path.join(home_dir(), "session.key")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    os.makedirs(home_dir(), exist_ok=True)
    key = secrets.token_bytes(32)
    with open(path, "wb") as f:
        f.write(key)
    return key


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_session(username: str, role: str, ttl: int = 8 * 3600) -> str:
    payload = json.dumps({"u": username, "r": role, "exp": int(time.time()) + ttl},
                         separators=(",", ":")).encode()
    body = _b64(payload)
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def get_user_state(username: str | None) -> dict | None:
    """按用户名取 {username, role, active}；不存在返回 None。"""
    if not username:
        return None
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT username, role, active FROM app_user WHERE username=?", (username,)
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def verify_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    expect = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expect):
        return None
    try:
        data = json.loads(_unb64(body))
    except Exception:
        return None
    if int(data.get("exp", 0)) < time.time():
        return None
    # v1.9.0：回查 app.db —— 停用 / 改角色立即生效，不用等 token 过期
    row = get_user_state(data.get("u"))
    if not row or not row["active"]:
        return None
    return {"username": row["username"], "role": row["role"]}


def can(role: str, need: str) -> bool:
    return _ROLE_RANK.get(role, 0) >= _ROLE_RANK.get(need, 99)