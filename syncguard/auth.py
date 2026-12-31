r"""账号与登录（v0.6.0，L2 小型团队版）。

设计取舍
--------
- 账号存 SYNCGUARD_HOME/users.json（本地 JSON 文档），与目标库解耦；不塞进被同步的库。
- 密码用 PBKDF2-HMAC-SHA256（20 万轮 + 每用户随机盐），不引第三方库。
- 会话是 HMAC 签名的 cookie，服务端不存 session 表；密钥在 SYNCGUARD_HOME/session.key。
  v1.9.0 起 verify_session 每次回查本地账号文件：被停用 → 会话立即失效；角色被改 → 以文件为准。
- 不开放注册：只能由管理员用 `syncguard user add` 建号，符合"由我给出账号"的约定。
- CSRF 目前只靠 SameSite=Lax（跨站 POST 不带 cookie）；更强的一次性 token 留到后续版本。
"""
from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import json
import os
import re
import secrets
import time

from syncguard import localstore
from syncguard.connstore import home_dir

ROLES = ("viewer", "operator", "admin")
_ROLE_RANK = {"viewer": 1, "operator": 2, "admin": 3}
PBKDF2_ROUNDS = 200_000
COOKIE_NAME = "sg_session"
_USERS_FILE = "users.json"
# v4.0.0：账号名直接当工作区目录名，建号时就要和 workspace.check_username 同一套规则挡住路径字符
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")


class AuthError(RuntimeError):
    pass


def users_path() -> str:
    return localstore.path_for(_USERS_FILE)


def _empty_doc() -> dict:
    return {"users": {}}


def _users_map(doc: dict) -> dict:
    if not isinstance(doc, dict):
        raise AuthError("账号数据文件格式错误：users.json")
    users = doc.get("users")
    if users is None:
        users = {}
        doc["users"] = users
    if not isinstance(users, dict):
        raise AuthError("账号数据文件格式错误：users.json")
    return users


def _user_view(username: str, raw: object) -> dict:
    if not isinstance(raw, dict):
        raise AuthError(f"账号数据格式错误：{username}")
    return {
        "username": raw.get("username") or username,
        "role": raw.get("role") or "",
        "active": 1 if raw.get("active") else 0,
        "created_at": raw.get("created_at") or "",
    }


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
    if not _USERNAME_RE.fullmatch(username) or username in (".", ".."):
        raise AuthError("用户名需为 2~32 位字母、数字、下划线、点或连字符")
    if role not in ROLES:
        raise AuthError(f"角色只能是 {'/'.join(ROLES)}")
    pwd_hash = hash_password(password)
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def apply(doc: dict) -> dict:
        users = _users_map(doc)
        if username in users:
            raise AuthError(f"用户名已存在：{username}")
        users[username] = {
            "username": username,
            "role": role,
            "pwd_hash": pwd_hash,
            "active": 1,
            "created_at": created_at,
        }
        return doc

    localstore.update_json(_USERS_FILE, _empty_doc(), apply)


def list_users() -> list[dict]:
    doc = localstore.read_json(_USERS_FILE, _empty_doc())
    users = _users_map(doc)
    return [_user_view(name, users[name]) for name in sorted(users)]


def set_password(username: str, password: str) -> None:
    pwd_hash = hash_password(password)

    def apply(doc: dict) -> dict:
        users = _users_map(doc)
        if username not in users:
            raise AuthError(f"用户不存在：{username}")
        users[username]["pwd_hash"] = pwd_hash
        return doc

    localstore.update_json(_USERS_FILE, _empty_doc(), apply)


def set_active(username: str, active: bool) -> None:
    def apply(doc: dict) -> dict:
        users = _users_map(doc)
        if username not in users:
            raise AuthError(f"用户不存在：{username}")
        users[username]["active"] = 1 if active else 0
        return doc

    localstore.update_json(_USERS_FILE, _empty_doc(), apply)


def set_role(username: str, role: str) -> None:
    if role not in ROLES:
        raise AuthError(f"角色只能是 {'/'.join(ROLES)}")

    def apply(doc: dict) -> dict:
        users = _users_map(doc)
        if username not in users:
            raise AuthError(f"用户不存在：{username}")
        users[username]["role"] = role
        return doc

    localstore.update_json(_USERS_FILE, _empty_doc(), apply)


@functools.lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """假密码哈希（v2.0.1）：账号不存在时也跑一遍 PBKDF2。

    以前不存在 / 已停用的账号直接 return，跳过了 20 万轮计算，响应时间差
    能用来枚举有效用户名。缓存一份固定哈希，开销与真校验一致。
    """
    return hash_password("syncguard-dummy-password")

def verify_login(username: str, password: str) -> dict | None:
    doc = localstore.read_json(_USERS_FILE, _empty_doc())
    raw = _users_map(doc).get(username)
    if not isinstance(raw, dict) or not raw.get("active"):
        verify_password(password, _dummy_hash())
        return None
    if not verify_password(password, raw.get("pwd_hash") or ""):
        return None
    return {"username": raw.get("username") or username, "role": raw.get("role") or ""}


def ensure_bootstrap() -> str | None:
    """首次运行时建一个 admin，返回随机初始密码（只这一次）；已有人则返回 None。"""
    doc = localstore.read_json(_USERS_FILE, _empty_doc())
    if _users_map(doc):
        return None
    pwd = secrets.token_urlsafe(9)
    pwd_hash = hash_password(pwd)
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    created = False

    def apply(current: dict) -> dict:
        nonlocal created
        users = _users_map(current)
        if users:
            return current
        users["admin"] = {
            "username": "admin",
            "role": "admin",
            "pwd_hash": pwd_hash,
            "active": 1,
            "created_at": created_at,
        }
        created = True
        return current

    localstore.update_json(_USERS_FILE, _empty_doc(), apply)
    return pwd if created else None


# ---------------- 会话 ----------------
def _secret() -> bytes:
    path = os.path.join(home_dir(), "session.key")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    os.makedirs(home_dir(), exist_ok=True)
    key = secrets.token_bytes(32)
    # v2.0.1：session.key 是唯一的会话签名密钥，能读它就能离线伪造任意角色的 token。
    # 用 0600 创建（Windows 上 chmod 只对当前用户生效，仍比默认 0644 好）；
    # 已存在的旧文件也收紧一次权限。
    if not os.path.exists(path):
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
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
    doc = localstore.read_json(_USERS_FILE, _empty_doc())
    raw = _users_map(doc).get(username)
    if not isinstance(raw, dict):
        return None
    return {
        "username": raw.get("username") or username,
        "role": raw.get("role") or "",
        "active": 1 if raw.get("active") else 0,
    }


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
    # v1.9.0：回查本地账号文件 —— 停用 / 改角色立即生效，不用等 token 过期
    row = get_user_state(data.get("u"))
    if not row or not row["active"]:
        return None
    return {"username": row["username"], "role": row["role"]}


def can(role: str, need: str) -> bool:
    return _ROLE_RANK.get(role, 0) >= _ROLE_RANK.get(need, 99)