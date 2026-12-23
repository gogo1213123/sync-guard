"""用户管理 API（v1.6.0，管理员专用）。

- 账号与密码逻辑复用 syncguard.auth，不重复实现。
- 所有接口要求 admin；所有写操作要求 CSRF。
- 防呆：不能停用/降级自己；不能停用/降级最后一个启用的 admin。
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from syncguard import auth
from webapp.api_v1 import _need, _need_csrf, err

router = APIRouter(prefix="/api/v1")

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")
_MIN_PASSWORD_LEN = 8
_ROLE_TEXT = "/".join(auth.ROLES)


def _public_user(row: dict) -> dict:
    return {
        "username": row["username"],
        "role": row["role"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
    }


def _find_user(username: str) -> tuple[dict | None, list[dict]]:
    users = auth.list_users()
    for user in users:
        if user["username"] == username:
            return user, users
    return None, users


def _enabled_admin_count(users: list[dict]) -> int:
    return sum(1 for u in users if u["active"] and u["role"] == "admin")


async def _json_object(request: Request):
    try:
        body = await request.json()
    except Exception:
        return None, err(400, "请求体必须是合法的 JSON 对象")
    if not isinstance(body, dict):
        return None, err(400, "请求体必须是 JSON 对象")
    return body, None


def _auth_write_error(name: str, exc: auth.AuthError):
    if "用户不存在" in str(exc):
        return err(404, f"用户不存在：{name}")
    return err(400, str(exc))


@router.get("/users")
async def list_users_api(request: Request):
    _sess, bad = _need(request, "admin")
    if bad:
        return bad
    return {"items": [_public_user(u) for u in auth.list_users()]}


@router.post("/users")
async def create_user_api(request: Request):
    _sess, bad = _need(request, "admin")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body, bad = await _json_object(request)
    if bad:
        return bad

    raw_username = body.get("username")
    if not isinstance(raw_username, str):
        return err(400, "用户名需为 2~32 位字母、数字、下划线、点或连字符")
    username = raw_username.strip()
    if not _USERNAME_RE.fullmatch(username):
        return err(400, "用户名需为 2~32 位字母、数字、下划线、点或连字符")

    password = body.get("password")
    if not isinstance(password, str) or len(password) < _MIN_PASSWORD_LEN:
        return err(400, f"密码至少 {_MIN_PASSWORD_LEN} 位")

    role = body.get("role")
    if not isinstance(role, str) or role not in auth.ROLES:
        return err(400, f"角色只能是 {_ROLE_TEXT}")

    if any(u["username"] == username for u in auth.list_users()):
        return err(409, f"用户名已存在：{username}")
    try:
        auth.create_user(username, password, role)
    except auth.AuthError as e:
        if "已存在" in str(e):
            return err(409, str(e))
        return err(400, str(e))

    created, _ = _find_user(username)
    if created is None:
        return err(500, "用户已创建，但回读失败")
    # 创建资源成功 → 201 Created（与 api_v1 的 POST /connections 保持一致）
    return JSONResponse({"user": _public_user(created)}, status_code=201)


@router.post("/users/{name}/password")
async def reset_password_api(request: Request, name: str):
    _sess, bad = _need(request, "admin")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body, bad = await _json_object(request)
    if bad:
        return bad

    target, _ = _find_user(name)
    if target is None:
        return err(404, f"用户不存在：{name}")

    password = body.get("password")
    if not isinstance(password, str) or len(password) < _MIN_PASSWORD_LEN:
        return err(400, f"密码至少 {_MIN_PASSWORD_LEN} 位")

    try:
        auth.set_password(name, password)
    except auth.AuthError as e:
        return _auth_write_error(name, e)
    return {"ok": True}


@router.post("/users/{name}/active")
async def set_active_api(request: Request, name: str):
    sess, bad = _need(request, "admin")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body, bad = await _json_object(request)
    if bad:
        return bad

    target, users = _find_user(name)
    if target is None:
        return err(404, f"用户不存在：{name}")

    active = body.get("active")
    if not isinstance(active, bool):
        return err(400, "active 必须是布尔值")

    if not active and name == sess["username"]:
        return err(400, "不能停用自己")
    if (not active and target["active"] and target["role"] == "admin"
            and _enabled_admin_count(users) <= 1):
        return err(400, "不能停用最后一个启用的管理员（admin）")

    try:
        auth.set_active(name, active)
    except auth.AuthError as e:
        return _auth_write_error(name, e)
    return {"ok": True}


@router.post("/users/{name}/role")
async def set_role_api(request: Request, name: str):
    sess, bad = _need(request, "admin")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body, bad = await _json_object(request)
    if bad:
        return bad

    target, users = _find_user(name)
    if target is None:
        return err(404, f"用户不存在：{name}")

    role = body.get("role")
    if not isinstance(role, str) or role not in auth.ROLES:
        return err(400, f"角色只能是 {_ROLE_TEXT}")

    if name == sess["username"] and role != target["role"] and auth.can(target["role"], role):
        return err(400, "不能降级自己")
    if (target["role"] == "admin" and role != "admin" and target["active"]
            and _enabled_admin_count(users) <= 1):
        return err(400, "不能降级最后一个启用的管理员（admin）")

    try:
        auth.set_role(name, role)
    except auth.AuthError as e:
        return _auth_write_error(name, e)
    return {"ok": True}
