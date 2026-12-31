"""v1 JSON API（供 /app 的 Vue 前端调用）。

约定：
- 鉴权复用 Web 的 session cookie；未登录返回 401，角色不足返回 403。
- 写操作（POST/DELETE）必须带 X-CSRF-Token，且与 sg_csrf cookie 一致。
- 错误统一为 {"error": "...", "detail": ...}。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

import yaml
from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import JSONResponse

from syncguard import auth
from syncguard import catalog as cat
from syncguard import connstore as cs
from syncguard import control
from syncguard import dbprobe
from syncguard import dialect as dg
from syncguard import engine
from syncguard import interface as iface
from syncguard import jobstore
from syncguard import localstore
from syncguard import layers as lay
from syncguard import lineage as lin
from syncguard import mapping as mp
from syncguard import metrics as mx
from syncguard import preflight as pf
from syncguard import quality as qual
from syncguard import query as qy
from syncguard import reconcile as rc
from syncguard import scheduler as sch
from syncguard import taskq
from syncguard import security as sec
from syncguard import workspace
from syncguard import standards as std
from syncguard import stdtables as st
from syncguard.config import ConfigError, load_job
from syncguard.db import Db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 应用只读取用户自己的作业目录（仓库外）；仓库里的 examples/jobs 只作参考示例。
JOBS_DIR = jobstore.user_jobs_dir()
_DEFAULT_JOBS_DIR = JOBS_DIR          # v4.0.0：测试 monkeypatch 了 JOBS_DIR 就沿用那个目录

router = APIRouter(prefix="/api/v1")


# ---------------- 工具 ----------------
def err(status: int, msg: str, detail=None):
    return JSONResponse({"error": msg, "detail": detail}, status_code=status)


def _uid(sess) -> str:
    """v4.0.0：当前登录账号名（账号之间互相独立，一切状态按它分目录 / 分归属）。"""
    return str((sess or {}).get("username") or "")


def _jobs_dir(sess=None) -> str:
    """当前账号的作业目录：SYNCGUARD_HOME/users/<账号>/jobs。

    兼容旧调用 / 测试：api_v1.JOBS_DIR 被 monkeypatch 成别的目录时，一律用那个目录。
    """
    if JOBS_DIR != _DEFAULT_JOBS_DIR:
        return JOBS_DIR
    if not sess:
        return JOBS_DIR
    return jobstore.jobs_dir_for(_uid(sess))


def _runs_dir(sess) -> str:
    """当前账号新建作业的默认 run_dir（SYNCGUARD_HOME/users/<账号>/runs）。"""
    return jobstore.runs_dir_for(_uid(sess))


def _job_path(sess=None) -> str:
    """默认作业：优先 SYNCGUARD_JOB，其次**当前账号**作业目录里的第一个**同步**作业。

    映射规格（带 fields）不算同步作业 —— 它的执行入口在「字段映射」页；
    以前把映射规格当默认同步作业 → 运行记录 / 质量 等页面报 ConfigError: 缺少 'columns'。
    """
    env = os.environ.get("SYNCGUARD_JOB")
    if env and os.path.isfile(env):
        return env
    jobs_dir = _jobs_dir(sess)
    try:
        files = sorted(fn for fn in os.listdir(jobs_dir) if fn.endswith(".yaml"))
    except OSError:
        return ""
    for fn in files:
        path = os.path.join(jobs_dir, fn)
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
        except Exception:
            continue
        if str(raw.get("kind") or "") in ("", "sync") and "fields" not in raw:
            return path
    return ""


def _load_cfg_any(path: str, owner: str = ""):
    """作业 YAML → JobConfig：同步作业走 load_job；映射规格（带 fields）走 mp.load_mapping(path).to_job()。

    映射页的「同步」也写 ctl_batch（job = 映射名），所以运行记录 / 质量 等页面也要能读映射规格。
    v4.0.0：owner = 当前账号 → 写进 cfg.owner（ctl_batch.owner / 作业锁都按账号隔离）。
    """
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    if "fields" in raw:
        cfg = mp.load_mapping(path).to_job()
    else:
        cfg = load_job(path)
    cfg.owner = owner or ""
    return cfg


def _session(request: Request):
    return auth.verify_session(request.cookies.get(auth.COOKIE_NAME))


def _need(request: Request, role: str = "viewer"):
    """返回 (session, None) 或 (None, 错误响应)。"""
    sess = _session(request)
    if not sess:
        return None, err(401, "未登录")
    if not auth.can(sess["role"], role):
        return None, err(403, f"需要 {role} 及以上权限，当前是 {sess['role']}")
    return sess, None


def _need_csrf(request: Request):
    cookie = request.cookies.get("sg_csrf")
    header = request.headers.get("X-CSRF-Token")
    if not cookie or not header or cookie != header:
        return err(403, "CSRF 校验失败（缺少或错误的 X-CSRF-Token）")
    return None


def _job_file(name: str, sess=None) -> str:
    """按名称找**当前账号**作业目录下的 {name}.yaml；禁止路径穿越。"""
    if not name or "/" in name or "\\" in name or ".." in name:
        return ""
    jobs_dir = _jobs_dir(sess)
    try:
        files = os.listdir(jobs_dir)
    except OSError:
        return ""
    for fn in files:
        if fn.endswith(".yaml") and os.path.splitext(fn)[0] == name:
            return os.path.join(jobs_dir, fn)
    return ""


_JOB_NAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff][A-Za-z0-9_.\-\u4e00-\u9fff]{0,63}$")


def _clean_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
    return out


def _job_summary(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.loads(json.dumps(__import__("yaml").safe_load(f) or {}, default=str))
    is_mapping = "fields" in raw
    kind = str(raw.get("kind") or "")
    src = (raw.get("left") if kind == "join" else raw.get("source")) or {}
    tgt = raw.get("target") or {}
    return {
        "id": os.path.splitext(os.path.basename(path))[0],
        "name": raw.get("name") or os.path.splitext(os.path.basename(path))[0],
        "description": raw.get("description") or "",
        "type": ("aggregate" if kind == "aggregate" else
                 "join" if kind == "join" else
                 ("mapping" if is_mapping else "sync")),
        "source_table": src.get("table"),
        "target_table": tgt.get("table"),
        "source_ref": src.get("connection") or src.get("dsn"),
        "target_ref": tgt.get("connection") or tgt.get("dsn"),
        "source_connection": src.get("connection") or "",
        "target_connection": tgt.get("connection") or "",
        "write_mode": ((raw.get("write") or {}).get("mode")) if not is_mapping else None,
        "field_count": len(raw.get("fields") or []) if is_mapping else len(raw.get("columns") or []),
    }


# ---------------- 认证 ----------------
# v2.0.1：登录失败限流（IP + 用户名维度、5 分钟窗口）。之前没有任何限制，
# 可以无限爆力，也能靠 401 响应时间枚举有效账号。
_LOGIN_FAILS: dict[str, list[float]] = {}
_LOGIN_LOCK = threading.Lock()
_LOGIN_WINDOW_SEC = 300
_LOGIN_MAX_FAILS = 5

def _login_key(request: Request, username: str) -> str:
    ip = request.client.host if request.client else ""
    return f"{ip}|{username}".lower()

def _login_blocked(key: str) -> bool:
    now = time.time()
    with _LOGIN_LOCK:
        hits = [t for t in _LOGIN_FAILS.get(key, []) if now - t < _LOGIN_WINDOW_SEC]
        _LOGIN_FAILS[key] = hits
        return len(hits) >= _LOGIN_MAX_FAILS

def _login_record(key: str, ok: bool) -> None:
    now = time.time()
    with _LOGIN_LOCK:
        if ok:
            _LOGIN_FAILS.pop(key, None)
            return
        hits = [t for t in _LOGIN_FAILS.get(key, []) if now - t < _LOGIN_WINDOW_SEC]
        hits.append(now)
        _LOGIN_FAILS[key] = hits
        if len(_LOGIN_FAILS) > 1000:   # 免费增长：把过期的 key 扫一遍
            stale = [k for k, v in _LOGIN_FAILS.items()
                     if not v or now - v[-1] > _LOGIN_WINDOW_SEC]
            for k in stale:
                _LOGIN_FAILS.pop(k, None)

@router.post("/auth/login")
async def login(request: Request):
    body = await request.json()
    username = (body.get("username") or "").strip()
    key = _login_key(request, username)
    if _login_blocked(key):
        return err(429, "登录失败次数过多，请 5 分钟后再试")
    user = auth.verify_login(username, body.get("password") or "")
    if not user:
        _login_record(key, False)
        return err(401, "用户名或密码错误")
    _login_record(key, True)
    token = auth.sign_session(user["username"], user["role"])
    out = JSONResponse({"user": user})
    out.set_cookie(auth.COOKIE_NAME, token, httponly=True, samesite="lax", max_age=8 * 3600, path="/")
    out.set_cookie("sg_csrf", __import__("secrets").token_urlsafe(24),
                   httponly=False, samesite="lax", max_age=8 * 3600, path="/")
    return out


@router.post("/auth/logout")
async def logout(request: Request):
    bad = _need_csrf(request)
    if bad:
        return bad
    _db_session_clear(request)
    out = JSONResponse({"ok": True})
    out.delete_cookie(auth.COOKIE_NAME, path="/")
    out.delete_cookie("sg_csrf", path="/")
    return out


@router.get("/auth/me")
async def me(request: Request):
    sess, bad = _need(request)
    if bad:
        return bad
    return {"user": sess}


# ---------------- 连接 ----------------
CONNECTION_TYPES = [
    {"type": "postgres", "display": "PostgreSQL", "default_port": 5432,
     "dsn_hint": "postgresql://user@host:5432/db"},
    {"type": "mysql", "display": "MySQL", "default_port": 3306,
     "dsn_hint": "mysql://user@host:3306/db"},
]


@router.get("/connection-types")
async def connection_types(request: Request):
    sess, bad = _need(request)
    if bad:
        return bad
    out = []
    for t in CONNECTION_TYPES:
        d = dg.BY_NAME[t["type"]]
        out.append({**t, "capabilities": sorted(d.capabilities)})
    return {"items": out}


@router.post("/connections/probe")
async def probe_connection(request: Request):
    """测试"还没保存"的连接参数（Navicat 表单里的"测试连接"）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    try:
        dsn = cs.build_dsn((body.get("type") or "").strip(), (body.get("host") or "").strip(),
                           body.get("port"), (body.get("database") or "").strip(),
                           (body.get("username") or "").strip())
        pw = body.get("password")
        if pw:
            dsn = cs.with_password(dsn, pw)
        info = dg.probe(dsn)
    except cs.ConnError as e:
        return err(422, str(e))
    except dg.DialectError as e:
        return err(422, str(e))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    return {"ok": True, "dialect": info["declared"], "server_version": info["server_version"],
            "match": info["match"], "dsn": dg.mask_dsn(dsn)}

def _is_admin(sess) -> bool:
    return str((sess or {}).get("role") or "") == "admin"


def _conn_hidden(sess, p) -> bool:
    """v3.0.3：admin_only 的连接（测试库）—— 非 admin 角色看不到，也拿不到它的字段 / 测试连接。"""
    return bool(getattr(p, "admin_only", False)) and not _is_admin(sess)


@router.get("/connections")
async def list_connections(request: Request):
    sess, bad = _need(request)
    if bad:
        return bad
    items = []
    for p in cs.all_profiles():
        if _conn_hidden(sess, p):
            continue                       # v3.0.3：测试库只给管理员看；其他角色看到的是实际部署的连接
        try:
            dialect = p.dialect.name
        except Exception:
            dialect = "unknown"
        items.append({"name": p.name, "dialect": dialect, "dsn": dg.mask_dsn(p.dsn),
                      "note": p.note, "store": p.store,
                      "type": p.db_type or dialect, "host": p.host, "port": p.port,
                      "database": p.database, "username": p.username,
                      "admin_only": bool(getattr(p, "admin_only", False))})
    return {"items": items, "home": cs.home_dir()}


@router.post("/connections")
async def create_connection(request: Request):
    # v4.0.1：操作员也能建连接 —— 操作员 = 能干活的账号（作业 / 映射 / 调度 / 连接都能自己配）
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    name = (body.get("name") or "").strip()
    note = body.get("note") or ""
    store = body.get("store") or "local"
    overwrite = bool(body.get("overwrite"))
    # v3.0.3：仅管理员可见（测试库）。v4.0.1：这个标记只有管理员能设（操作员传了也按 False）
    admin_only = bool(body.get("admin_only")) and _is_admin(sess)
    if store == "repo" and not _is_admin(sess):
        return err(403, "仓库内连接档案只能由管理员维护（存本机请用 store=local）")
    try:
        _old = cs.find(name)
    except cs.ConnError:
        _old = None
    if _old is not None and _conn_hidden(sess, _old):
        return err(404, f"找不到连接：{name}")         # 仅管理员可见的连接：非管理员当它不存在
    try:
        if body.get("dsn"):
            p = cs.add(name, body["dsn"], note, store, overwrite, admin_only)
        else:
            p = cs.add_from_fields(name, (body.get("type") or "").strip(),
                                   (body.get("host") or "").strip(), body.get("port"),
                                   (body.get("database") or "").strip(),
                                   (body.get("username") or "").strip(),
                                   note, store, overwrite, admin_only)
    except cs.ConnError as e:
        return err(409, str(e))
    except dg.DialectError as e:
        return err(422, str(e))
    return JSONResponse({"name": p.name, "dialect": p.dialect.name,
                         "dsn": dg.mask_dsn(p.dsn), "store": p.store,
                         "admin_only": bool(p.admin_only)}, status_code=201)


@router.delete("/connections/{name}")
async def delete_connection(request: Request, name: str, store: str | None = None):
    sess, bad = _need(request, "operator")          # v4.0.1：操作员也能删本机连接
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    try:
        p = cs.find(name)
    except cs.ConnError as e:
        return err(404, str(e))
    if _conn_hidden(sess, p):                       # 仅管理员可见的连接：非管理员当它不存在
        return err(404, f"找不到连接：{name}")
    # 仓库内 demo 档案只读：界面上点一次删除就会把 connections.yaml 清空（v0.7.1 的事故）
    if p.store == "repo" or store == "repo":
        return err(403, "仓库内 demo 连接只能在文件里维护，界面不提供删除",
                   {"name": p.name, "store": "repo"})
    try:
        p = cs.remove(name, store or p.store)
    except cs.ConnError as e:
        return err(404, str(e))
    return {"ok": True, "name": p.name, "store": p.store}


@router.post("/connections/{name}/test")
async def test_connection(request: Request, name: str):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json() if await request.body() else {}
    try:
        p = cs.find(name)
    except cs.ConnError as e:
        return err(404, str(e))
    if _conn_hidden(sess, p):                      # v3.0.3：测试库对非管理员等于不存在
        return err(404, f"找不到连接：{name}")

    dsn = p.dsn
    pw = (body or {}).get("password")
    if pw:
        try:
            dsn = cs.with_password(dsn, pw)
        except cs.ConnError as e:
            return err(422, str(e))
    try:
        info = dg.probe(dsn)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}", {"name": p.name, "dsn": dg.mask_dsn(dsn)})
    env = {}
    try:                       # 连上就顺手解析一眼库：当前账号 / 默认 schema / 能不能建表
        _db = Db(dsn)
        try:
            env = dbprobe.env_summary(_db)
        finally:
            _db.close()
    except Exception:
        env = {}
    out = {"name": p.name, "dsn": dg.mask_dsn(p.dsn), "ok": True,
           "server_version": info["server_version"], "match": info["match"],
           "dialect": info["declared"]}
    out.update(env)
    return out



# ---------------- 可视化查询（只读） ----------------
# ---------------- 数据查询的「数据库登录」会话 ----------------
# 数据查询页点过「登录数据库」后，密码只保存在服务进程内存里（不落盘），按 web 登录 cookie 绑定：
# 切页面 / 刷新页面不用重输；点「断开」或退出登录就清掉；服务重启即失效。
_DB_SESSIONS: dict[str, dict] = {}
_DB_SESSION_TTL = 8 * 3600


def _db_key(request: Request) -> str:
    return request.cookies.get(auth.COOKIE_NAME) or ""


def _db_session(request: Request) -> dict | None:
    key = _db_key(request)
    item = _DB_SESSIONS.get(key) if key else None
    if not item:
        return None
    if item.get("exp", 0) < time.time():
        _DB_SESSIONS.pop(key, None)
        return None
    return item


def _db_session_clear(request: Request) -> None:
    key = _db_key(request)
    if key:
        _DB_SESSIONS.pop(key, None)


def _query_dsn(request: Request, body: dict):
    """{connection, password?} -> (dsn, None) 或 (None, 错误响应)。

    密码来源：body.password 优先；没有就用这个 web 会话里保存的数据库登录（/query/login 存的）。
    密码只在内存里拼进 DSN，不落盘、不打日志。
    """
    name = (body.get("connection") or "").strip()
    if not name:
        return None, err(422, "缺少 connection")
    try:
        p = cs.find(name)
    except cs.ConnError as e:
        return None, err(404, str(e))
    if _conn_hidden(_session(request), p):        # v3.0.3：测试库对非管理员等于不存在
        return None, err(404, f"找不到连接：{name}")
    dsn = p.dsn
    pw = body.get("password")
    if not pw:
        saved = _db_session(request)
        if saved and saved.get("connection") == name:
            pw = saved.get("password")
    if pw:
        try:
            dsn = cs.with_password(dsn, pw)
        except cs.ConnError as e:
            return None, err(422, str(e))
    return dsn, None


@router.post("/query/login")
async def query_login(request: Request):
    """登录数据库：验证连接可用后，把密码存进本 web 会话的内存（不落盘）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    name = (body.get("connection") or "").strip()
    if not name:
        return err(422, "缺少 connection")
    dsn, bad = _query_dsn(request, body)
    if bad:
        return bad
    try:
        tables = qy.list_tables(dsn)
    except Exception as e:
        return _query_fail(e, dsn)
    key = _db_key(request)
    if key:
        _DB_SESSIONS[key] = {"connection": name,
                             "password": body.get("password") or "",
                             "exp": time.time() + _DB_SESSION_TTL}
    return {"ok": True, "connection": name, "items": tables}


@router.post("/query/logout")
async def query_logout(request: Request):
    """断开数据库连接（清掉本会话内存里的密码）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    _db_session_clear(request)
    return {"ok": True}


@router.get("/query/session")
async def query_session(request: Request):
    """当前 web 会话里保存的数据库登录（切页 / 刷新后恢复用）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    item = _db_session(request)
    return {"connection": item["connection"] if item else None}


def _query_fail(e, dsn):
    if isinstance(e, qy.QueryError):
        return err(e.status, str(e))
    return err(502, f"{type(e).__name__}: {e}", {"dsn": dg.mask_dsn(dsn)})


@router.post("/query/tables")
async def query_tables(request: Request):
    """列出某个连接里可见的表 / 视图。"""
    sess, bad = _need(request)
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    dsn, bad = _query_dsn(request, body)
    if bad:
        return bad
    try:
        return {"items": qy.list_tables(dsn)}
    except Exception as e:
        return _query_fail(e, dsn)


@router.post("/query/columns")
async def query_columns(request: Request):
    """列出某张表的字段。"""
    sess, bad = _need(request)
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    dsn, bad = _query_dsn(request, body)
    if bad:
        return bad
    table = (body.get("table") or "").strip()
    if not table:
        return err(422, "缺少 table")
    try:
        return qy.list_columns(dsn, table)
    except Exception as e:
        return _query_fail(e, dsn)


@router.post("/query/rows")
async def query_rows(request: Request):
    """按表名 + 字段名取数（只读）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    dsn, bad = _query_dsn(request, body)
    if bad:
        return bad
    table = (body.get("table") or "").strip()
    if not table:
        return err(422, "缺少 table")
    try:
        return qy.select_rows(dsn, table, body.get("fields") or [], body.get("limit", qy.DEFAULT_LIMIT),
                              body.get("filters") or [])
    except Exception as e:
        return _query_fail(e, dsn)


# ---------------- 作业 ----------------
@router.get("/jobs")
async def list_jobs(request: Request):
    sess, bad = _need(request)
    if bad:
        return bad
    jobs_dir = _jobs_dir(sess)
    os.makedirs(jobs_dir, exist_ok=True)
    items = []
    for fn in sorted(os.listdir(jobs_dir)):
        if not fn.endswith(".yaml"):
            continue
        path = os.path.join(jobs_dir, fn)
        try:
            items.append(_job_summary(path))
        except Exception as e:
            items.append({"id": os.path.splitext(fn)[0], "name": fn, "type": "broken",
                          "error": f"{type(e).__name__}: {e}"})
    return {"items": items}


def _connection_profile(name: str, sess=None):
    name = (name or "").strip()
    if not name:
        return None, err(422, "请选择连接")
    try:
        p = cs.find(name)
    except cs.ConnError as e:
        return None, err(422, f"连接不存在：{name}（{e}）")
    if _conn_hidden(sess, p):                     # v3.0.3：测试库对非管理员等于不存在
        return None, err(404, f"找不到连接：{name}")
    return p, None


_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
_COLUMN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _norm_table(name: str) -> str:
    """``public.`` 是默认 schema，写配置时去掉前缀，和示例作业的写法保持一致。"""
    if name.lower().startswith("public."):
        return name.split(".", 1)[1]
    return name


_INT_TYPES = ("smallint", "integer", "bigint", "int", "int2", "int4", "int8",
              "serial", "bigserial", "smallserial")


def _shard_type_problem(conn_name: str, table: str, column: str) -> str:
    """分片列必须是整数列（引擎按整数区间切片）；读不到源表元数据时不做判断。"""
    try:
        profile = cs.find(conn_name)
        cols = qy.list_columns(profile.dsn, table).get("columns") or []
    except Exception:
        return ""
    hit = next((c for c in cols if str(c.get("name")) == column), None)
    if not hit:
        return ""
    tp = str(hit.get("type") or "").lower()
    if any(k in tp for k in _INT_TYPES):
        return ""
    return (f"分片列必须是整数列（例如 row_id）：{column} 的类型是 "
            f"{hit.get('type') or '未知'}")


@router.get("/connections/{name}/tables")
async def connection_tables(request: Request, name: str):
    """读取连接下的表清单，用于新建作业时选择源表/目标表。"""
    sess, bad = _need(request)
    if bad:
        return bad
    profile, bad = _connection_profile(name, sess)
    if bad:
        return bad
    try:
        return {"items": qy.list_tables(profile.dsn)}
    except Exception as e:
        return err(502, f"读取表清单失败：{type(e).__name__}: {e}")


@router.get("/connections/{name}/columns")
async def connection_columns(request: Request, name: str, table: str = ""):
    """读取指定表的字段清单，用于新建作业时选择主键和同步字段。"""
    sess, bad = _need(request)
    if bad:
        return bad
    if not table.strip():
        return err(422, "缺少 table")
    profile, bad = _connection_profile(name, sess)
    if bad:
        return bad
    try:
        return qy.list_columns(profile.dsn, table.strip())
    except qy.QueryError as e:
        return err(e.status, str(e))
    except Exception as e:
        return err(502, f"读取字段失败：{type(e).__name__}: {e}")


def _build_job_cfg(body: dict, name: str, sess=None):
    """校验新建 / 编辑作业的请求体；返回 (cfg, None) 或 (None, 错误响应)。"""
    if not _JOB_NAME_RE.match(name) or name in (".", ".."):
        return None, err(422, "作业名称需为 1-64 位中英文、数字、下划线或短横线")

    src_conn = str(body.get("source_connection") or "").strip()
    dst_conn = str(body.get("target_connection") or "").strip()
    for label, conn_name in (("源连接", src_conn), ("目标连接", dst_conn)):
        try:
            p_conn = cs.find(conn_name)
        except cs.ConnError as e:
            return None, err(422, f"{label}不存在：{conn_name or '未选择'}（{e}）")
        if _conn_hidden(sess, p_conn):   # v4.0.0：仅管理员可见的连接，非管理员按名引用也当不存在
            return None, err(404, f"找不到连接：{conn_name}")

    src_table = str(body.get("source_table") or "").strip()
    dst_table = str(body.get("target_table") or "").strip()
    for label, table in (("源表", src_table), ("目标表", dst_table)):
        if not table:
            return None, err(422, f"{label}不能为空")
        if not _TABLE_RE.match(table):
            return None, err(422, f"{label}名称不合法：{table}")
    src_table = _norm_table(src_table)
    dst_table = _norm_table(dst_table)

    columns = _clean_list(body.get("columns"))
    key = _clean_list(body.get("key"))
    if not columns:
        return None, err(422, "至少选择一个同步字段")
    bad_cols = [c for c in columns if not _COLUMN_RE.match(c)]
    if bad_cols:
        return None, err(422, f"字段名不合法：{', '.join(bad_cols[:5])}")
    if not key:
        return None, err(422, "至少选择一个主键")
    bad_keys = [k for k in key if not _COLUMN_RE.match(k)]
    if bad_keys:
        return None, err(422, f"主键名不合法：{', '.join(bad_keys[:5])}")
    if not set(key).issubset(set(columns)):
        return None, err(422, "主键必须包含在同步字段中")

    write_mode = str(body.get("write_mode") or "upsert").strip().lower()
    if write_mode == "append":
        write_mode = "insert"  # 兼容旧措辞；引擎 write.mode 取值是 upsert | insert
    if write_mode not in ("upsert", "insert"):
        return None, err(422, "写入模式只能是 upsert 或 insert")
    shard_column = str(body.get("shard_column") or "").strip()
    if not shard_column:
        shard_column = "row_id" if "row_id" in columns else key[0]
    if shard_column not in columns:
        return None, err(422, "分片列必须属于同步字段")
    bad_shard = _shard_type_problem(src_conn, src_table, shard_column)
    if bad_shard:
        return None, err(422, bad_shard)
    raw_shard = body.get("shard_size")
    try:
        shard_size = 5000 if raw_shard in (None, "") else int(raw_shard)
    except (TypeError, ValueError):
        return None, err(422, "分片大小必须是整数")
    if shard_size < 1 or shard_size > 10000000:
        return None, err(422, "分片大小需在 1 - 10000000 之间")

    cfg = {
        "name": name,
        "description": str(body.get("description") or "").strip()[:500],
        "layer": "存储层",
        "source": {"connection": src_conn, "table": src_table},
        "target": {"connection": dst_conn, "table": dst_table},
        "key": key,
        "columns": columns,
        "shard": {"column": shard_column, "size": shard_size},
        "page": {"size": 1000, "mode": "keyset"},
        "write": {"mode": write_mode, "unique_key": write_mode == "upsert",
                  "tech_columns": True, "empty_source": "abort"},
        "commit": {"mode": "per_shard"},
        "run_dir": _runs_dir(sess),
    }
    return cfg, None


def _write_job_yaml(path: str, cfg: dict) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)


def _editable_job_raw(path: str):
    """读取可编辑的同步作业配置；不是同步作业时返回 (None, 说明)。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except Exception as e:
        return None, f"作业配置无法解析：{type(e).__name__}: {e}"
    kind = str(raw.get("kind") or "")
    if "fields" in raw or kind in ("aggregate", "join"):
        return None, "只有同步作业可以编辑（映射 / 聚合 / 融合作业请用对应页面或命令行）"
    return raw, ""


@router.post("/jobs")
async def create_job(request: Request):
    """在当前用户的作业目录创建同步作业（不写仓库，不覆盖已有作业）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    name = str(body.get("name") or "").strip()
    if not _JOB_NAME_RE.match(name) or name in (".", ".."):
        return err(422, "作业名称需为 1-64 位中英文、数字、下划线或短横线")
    jobs_dir = _jobs_dir(sess)
    os.makedirs(jobs_dir, exist_ok=True)
    path = os.path.join(jobs_dir, f"{name}.yaml")
    if os.path.exists(path):
        return err(409, f"作业已存在：{name}")
    cfg, bad = _build_job_cfg(body, name, sess)
    if bad:
        return bad
    _write_job_yaml(path, cfg)
    return JSONResponse({"job": _job_summary(path)}, status_code=201)


@router.get("/jobs/{name}")
async def job_detail(request: Request, name: str):
    """编辑用的作业详情（只支持同步作业）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到作业：{name}")
    raw, msg = _editable_job_raw(path)
    if raw is None:
        return err(422, msg)
    src = raw.get("source") or {}
    tgt = raw.get("target") or {}
    shard = raw.get("shard") or {}
    write = raw.get("write") or {}
    return {"job": {
        "name": raw.get("name") or os.path.splitext(os.path.basename(path))[0],
        "description": raw.get("description") or "",
        "type": "sync",
        "source_connection": src.get("connection") or "",
        "source_table": src.get("table") or "",
        "target_connection": tgt.get("connection") or "",
        "target_table": tgt.get("table") or "",
        "key": list(raw.get("key") or []),
        "columns": list(raw.get("columns") or []),
        "shard_column": shard.get("column") or "",
        "shard_size": shard.get("size") or 5000,
        "write_mode": write.get("mode") or "upsert",
    }}


@router.put("/jobs/{name}")
async def update_job(request: Request, name: str):
    """修改已有同步作业的配置（只改用户作业目录里的 YAML，手写的 quality / page 等保留）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到作业：{name}")
    raw, msg = _editable_job_raw(path)
    if raw is None:
        return err(422, msg)
    body = await request.json()
    cfg, bad = _build_job_cfg(body, name, sess)
    if bad:
        return bad
    merged = dict(raw)                       # 保留手写的 quality / layer / page / commit 等
    for k in ("description", "source", "target", "key", "columns", "shard"):
        merged[k] = cfg[k]
    write = dict(raw.get("write") or {})
    write.update(cfg["write"])
    merged["write"] = write
    merged.setdefault("page", cfg["page"])
    merged.setdefault("commit", cfg["commit"])
    merged.setdefault("run_dir", cfg["run_dir"])
    merged["name"] = name
    _write_job_yaml(path, merged)
    return {"job": _job_summary(path)}


@router.delete("/jobs/{name}")
async def delete_job(request: Request, name: str):
    """删除当前用户作业目录中的作业配置（不删除数据库表）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到作业：{name}")
    try:
        os.remove(path)
    except OSError as e:
        return err(500, f"删除作业失败：{e}")
    return {"ok": True, "job": name}


@router.post("/jobs/{name}/init")
async def init_job(request: Request, name: str):
    """为同步作业补建缺失的源表、目标表和控制表结构（非破坏性，不 DROP 已有表）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到作业：{name}")
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    if str(raw.get("kind") or "") not in ("", "sync") or "fields" in raw:
        return err(422, "只支持同步作业初始化表结构")
    try:
        cfg = load_job(path)
        notes = engine.init_all(cfg, force=False)
    except dbprobe.DdlPermissionError as e:
        return err(409, str(e))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    return {"ok": True, "job": name,
            "ddl": [{"object": n["object"], "kind": n["kind"], "status": n["status"]}
                    for n in (notes or []) if n["status"] != "exists"]}

@router.post("/jobs/{name}/preflight")
async def job_preflight(request: Request, name: str):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到作业：{name}")
    with open(path, "r", encoding="utf-8") as f:
        _raw = __import__("yaml").safe_load(f) or {}
    if _raw.get("kind") == "aggregate":
        return {"job": name, "passed": True, "checks": [
            {"level": "PASS", "code": "AGG", "message": "聚合作业：无需预检，直接点「运行」"}]}
    if _raw.get("kind") == "join":
        return {"job": name, "passed": True, "checks": [
            {"level": "PASS", "code": "JOIN", "message": "融合作业：无需预检，直接点「运行」"}]}
    try:
        cfg = load_job(path)
        checks = pf.preflight(cfg)
    except ConfigError as e:
        return err(422, str(e))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    fails = [c for c in checks if c["level"] == "FAIL"]
    return {"job": name, "checks": checks, "passed": not fails}


@router.post("/jobs/{name}/run")
async def job_run(request: Request, name: str):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到作业：{name}")
    with open(path, "r", encoding="utf-8") as f:
        raw = __import__("yaml").safe_load(f) or {}
    if raw.get("kind") == "aggregate":
        try:
            from syncguard import aggregate as agg
            r = agg.run(agg.load_aggregate_job(path))
        except Exception as e:
            return err(502, f"{type(e).__name__}: {e}")
        return {"job": name, "operator": sess["username"],
                "stats": {"aggregate": True, "table": r["table"], "layer": r["layer"],
                          "read": r["rows"], "written": r["rows"], "batch_id": ""}}
    if raw.get("kind") == "join":
        try:
            from syncguard import join as jn
            r = jn.run(jn.load_join_job(path))
        except Exception as e:
            return err(502, f"{type(e).__name__}: {e}")
        return {"job": name, "operator": sess["username"],
                "stats": {"join": True, "table": r["table"], "layer": r["layer"],
                          "read": r["rows"], "written": r["rows"], "batch_id": ""}}
    if "fields" in raw:
        return err(422, "这是映射规格，请用 map 命令执行（映射页在 v0.8 提供）")
    try:
        cfg = load_job(path)
        cfg.owner = sess["username"]          # v4.0.0：批次归属当前账号
        stats = engine.run(cfg, log=lambda *a, **k: None)
    except engine.EmptySource as e:
        return err(409, f"源端为空，已熔断：{e}")
    except engine.JobBusy as e:
        return err(409, str(e))
    except dbprobe.DdlPermissionError as e:
        return err(409, str(e))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    return {"job": name, "stats": stats, "operator": sess["username"]}


# ---------------- 运行记录 ----------------
STALE_RUNNING_MINUTES = 15


def _active_task_jobs(sess=None) -> set[str]:
    """任务队列里还在排队 / 执行中的作业（只看当前账号的）：这些作业的 running 批次不算卡死。"""
    try:
        return {str(t.get("job") or "") for t in taskq.list_tasks(50, owner=_uid(sess) or None)
                if str(t.get("status") or "") in ("queued", "running")}
    except Exception:
        return set()


def _heal_stale_running(tgt, sess=None, minutes: int = STALE_RUNNING_MINUTES) -> int:
    """把长时间停在 running、又没有活动任务的批次标记为 failed（进程被杀 / 异常没收尾）。

    v4.0.0：只收当前账号自己的批次（升级前没有 owner 的老批次 owner 为空，也算）。
    """
    uid = _uid(sess)
    try:
        if uid:
            rows = tgt.rows(
                "SELECT batch_id, job FROM ctl_batch WHERE status='running' "
                "AND started_at < now() - (? * interval '1 minute') "
                "AND (owner = ? OR owner IS NULL)",
                (int(minutes), uid))
        else:
            rows = tgt.rows(
                "SELECT batch_id, job FROM ctl_batch WHERE status='running' "
                "AND started_at < now() - (? * interval '1 minute')",
                (int(minutes),))
    except Exception:
        return 0
    if not rows:
        return 0
    active = _active_task_jobs(sess)
    healed = 0
    for b in rows:
        if str(b.get("job") or "") in active:
            continue
        reason = (f"运行进程没有收尾（超过 {int(minutes)} 分钟仍是 running），"
                  "系统已自动标记失败；可重新运行该作业，或对这个批次执行回滚")
        try:
            control.mark_failed(tgt, b["batch_id"], reason)
            healed += 1
        except Exception:
            continue
    return healed


def _runs_job(sess, name: str | None):
    """按作业名找配置；不传就取默认作业；没有作业时返回空路径。"""
    if not name:
        return _job_path(sess), None
    path = _job_file(name, sess)
    if not path:
        return None, err(404, f"找不到作业：{name}")
    return path, None


def _batch_visible(batch, sess) -> bool:
    """v4.0.0：批次归属校验 —— 只看自己的批次；升级前的老批次（owner 为空）仍可见。"""
    if batch is None:
        return False
    owner = str(dict(batch).get("owner") or "")
    return (not owner) or owner == _uid(sess)


@router.get("/runs")
async def list_runs(request: Request, limit: int = 20, job: str | None = None):
    sess, bad = _need(request)
    if bad:
        return bad
    path, bad = _runs_job(sess, job)
    if bad:
        return bad
    if not path:
        return {"items": [], "job": ""}
    try:
        c = _load_cfg_any(path, _uid(sess))
    except ConfigError:
        # 聚合作业 / 融合作业 / 指标作业不写 ctl_batch（没有批次记录）—— 不算错误
        name = job or os.path.splitext(os.path.basename(path))[0]
        return {"items": [], "job": name, "note": "这类作业不写批次记录（ctl_batch）"}
    try:
        tgt = Db(c.target_dsn)
        try:
            control.ensure_control(tgt)
            _heal_stale_running(tgt, sess)
            uid = _uid(sess)
            if uid:      # v4.0.0：只看当前账号自己的批次（升级前 owner 为空的老批次仍可见）
                rows = tgt.rows(
                    "SELECT * FROM ctl_batch WHERE owner = ? OR owner IS NULL "
                    "ORDER BY started_at DESC LIMIT ?", (uid, int(limit)))
            else:
                rows = tgt.rows("SELECT * FROM ctl_batch ORDER BY started_at DESC LIMIT ?", (int(limit),))
            items = []
            for b in rows:
                m = mx.batch_metrics(tgt, b["batch_id"])
                items.append({
                    "batch_id": b["batch_id"], "job": b["job"], "status": b["status"],
                    "started_at": str(b["started_at"]), "finished_at": str(b["finished_at"] or ""),
                    "rows_written": m.get("rows_written", 0),
                    "wall_seconds": m.get("wall_seconds"),
                    "rows_per_sec": m.get("rows_per_sec"),
                    "shards_committed": m.get("shards_committed", 0),
                    "shards": m.get("shards", 0),
                })
            return {"items": items, "job": c.name}
        finally:
            tgt.close()
    except Exception as e:
        return {"items": [], "warning": f"{type(e).__name__}: {e}"}


@router.get("/runs/{batch_id}")
async def run_detail(request: Request, batch_id: str, job: str | None = None):
    sess, bad = _need(request)
    if bad:
        return bad
    path, bad = _runs_job(sess, job)
    if bad:
        return bad
    if not path:
        return err(422, "还没有同步作业：请先在「作业」页新建一个作业")
    try:
        c = _load_cfg_any(path, _uid(sess))
        tgt = Db(c.target_dsn)
        try:
            control.ensure_control(tgt)
            _heal_stale_running(tgt, sess)
            b = control.get_batch(tgt, batch_id)
            if not b or not _batch_visible(b, sess):
                return err(404, f"批次不存在：{batch_id}")
            shards = control.list_shards(tgt, batch_id)
            recon = tgt.rows("SELECT * FROM ctl_recon WHERE batch_id=? ORDER BY layer", (batch_id,))
            return {
                "batch": {k: str(v) if v is not None else None for k, v in dict(b).items()},
                "shards": [{k: str(v) if v is not None else None for k, v in s.items()} for s in shards],
                "recon": [{"layer": r["layer"], "status": r["status"], "detail": r["detail"]} for r in recon],
                "metrics": mx.batch_metrics(tgt, batch_id),
            }
        finally:
            tgt.close()
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.post("/runs/{batch_id}/reconcile")
async def run_reconcile(request: Request, batch_id: str, job: str | None = None):
    """对某个批次重跑四层对账（结果写 ctl_recon）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path, bad = _runs_job(sess, job)
    if bad:
        return bad
    if not path:
        return err(422, "还没有同步作业：请先在「作业」页新建一个作业")
    try:
        cfg = _load_cfg_any(path, _uid(sess))
        tgt = Db(cfg.target_dsn)
        try:
            control.ensure_control(tgt)
            b = control.get_batch(tgt, batch_id)
            if not b or not _batch_visible(b, sess):
                return err(404, f"批次不存在：{batch_id}")
        finally:
            tgt.close()
        res = rc.reconcile(cfg, batch_id=batch_id)
    except Exception as e:
        msg = str(e)
        if "批次不存在" in msg:
            return err(404, msg)
        return err(502, f"{type(e).__name__}: {e}")
    return {"batch_id": batch_id, "passed": res["passed"],
            "layers": [{"layer": l["layer"], "status": l["status"]} for l in res.get("layers", [])]}

# ---------------- 数据质量（架构图：数据管理 / 数据质量管理） ----------------
def _sync_job_cfg(sess, job: str | None):
    """按作业名取同步作业配置；不传就取**当前账号**作业目录里的默认同步作业。"""
    if job:
        path = _job_file(job, sess)
        if not path:
            return None, err(404, f"找不到作业：{job}")
    else:
        path = _job_path(sess)
        if not path:
            return None, err(422, "还没有同步作业：请先在「作业」页新建一个作业")
    try:
        return _load_cfg_any(path, _uid(sess)), None
    except ConfigError as e:
        return None, err(422, str(e))
    except FileNotFoundError:
        return None, err(422, "还没有同步作业：请先在「作业」页新建一个作业")


@router.get("/quality")
async def get_quality(request: Request, job: str | None = None):
    """质量规则（来自作业配置）+ 最近一次全表检查结果（ctl_quality，batch_id 为空串）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:
        control.ensure_control(tgt)
        rows = tgt.rows("SELECT * FROM ctl_quality WHERE batch_id='' ORDER BY rule_id")
        results = []
        for r in rows:
            try:
                detail = json.loads(r["detail"] or "{}")
            except Exception:
                detail = {}
            results.append({
                "rule_id": r["rule_id"], "status": r["status"],
                "checked_rows": r["checked_rows"], "failed_rows": r["failed_rows"],
                "detail": detail, "checked_at": str(r["checked_at"] or ""),
            })
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()
    return {"job": cfg.name, "table": cfg.target_table,
            "rules": cfg.quality_rules or [], "results": results}


@router.post("/quality/run")
async def run_quality(request: Request, job: str | None = None):
    """立即跑一次质量检查（全表口径，结果写 ctl_quality）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    try:
        return qual.check(cfg)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


# ---------------- 数据标准（架构图：数据质量管理的码表 / 数据标准） ----------------
@router.get("/standards")
async def get_standards(request: Request, job: str | None = None):
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:
        std.ensure_standards(tgt)
        sets = tgt.rows(
            "SELECT set_code, set_name, standard_no, standard_kind, verified, note "
            "FROM std_code_set ORDER BY set_code")
        counts = {r["set_code"]: r["n"] for r in tgt.rows(
            "SELECT set_code, COUNT(*) AS n FROM std_code_item GROUP BY set_code")}
        for s in sets:
            s["items"] = counts.get(s["set_code"], 0)
        rep = std.check_report(tgt, cfg.target_table)
        cov = std.coverage()
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()
    return {"job": cfg.name, "table": cfg.target_table, "sets": sets,
            "report": rep, "coverage": cov}


@router.post("/standards/seed")
async def seed_standards_api(request: Request, job: str | None = None):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:
        n = std.seed_standards(tgt)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()
    return {"ok": True, "seeded": n}


@router.post("/standards/view")
async def std_view_api(request: Request, job: str | None = None):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:
        ok = std.ensure_std_view(tgt, cfg.target_table, cfg.tech_columns)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()
    return {"ok": ok, "view": std.STD_VIEW}


@router.get("/standards/{set_code}/items")
async def std_items(request: Request, set_code: str, job: str | None = None):
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:
        std.ensure_standards(tgt)
        rows = tgt.rows(
            "SELECT code, name, sort_no, note FROM std_code_item WHERE set_code=? "
            "ORDER BY sort_no, code", (set_code,))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()
    return {"set_code": set_code, "items": rows}

# ---------------- 数仓目录（架构图：数据管理 / 元数据管理） ----------------
@router.get("/catalog")
async def get_catalog(request: Request, job: str | None = None):
    """扫描目标库（PostgreSQL）：表 / 字段 / 注释覆盖 + 最近快照 + 最近结构漂移。"""
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:

        cat.ensure_catalog(tgt)
        tables = cat.scan(tgt)
        for t in tables:
            t["size"] = cat.pretty_bytes(t["total_bytes"])
        latest = cat.latest_snapshot(tgt)
        drift = cat.recent_drift(tgt, 30)
        total_cols = sum(t["column_count"] for t in tables)
        commented = sum(t["commented_columns"] for t in tables)
        return {
            "job": cfg.name, "schema": "public", "tables": tables,
            "latest": ({"snap_id": latest["snap_id"], "taken_at": str(latest["taken_at"])}
                       if latest else None),
            "drift": [{**d, "detected_at": str(d["detected_at"])} for d in drift],
            "coverage": {"total_cols": total_cols, "commented": commented,
                         "pct": round(commented / total_cols * 100) if total_cols else 0},
        }
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()


@router.post("/catalog/snapshot")
async def catalog_snapshot(request: Request, job: str | None = None):
    """拍一次结构快照；和上一次快照比对，产出漂移记录。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:

        return cat.take_snapshot(tgt)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()


@router.get("/catalog/table")
async def catalog_table(request: Request, schema: str = "public", table: str = "",
                        job: str | None = None):
    """单表详情：字段 + 索引 + 精确行数。"""
    sess, bad = _need(request)
    if bad:
        return bad
    if not table:
        return err(422, "缺少 table")
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:

        found = [t for t in cat.scan(tgt) if t["schema"] == schema and t["table"] == table]
        if not found:
            return err(404, f"表不存在：{schema}.{table}")
        t = found[0]
        t["size"] = cat.pretty_bytes(t["total_bytes"])
        return {"table": t, "row_count": cat.exact_row_count(tgt, schema, table),
                "indexes": cat.indexes(tgt, schema, table)}
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()


# ---------------- 字段映射（架构图：数据封装 / 映射规格） ----------------
def _mapping_job(sess, name: str | None):
    """按名字找映射规格；不传就取**当前账号**作业目录下第一个带 fields 的配置。"""
    if name:
        path = _job_file(name, sess)
        if not path:
            return None, err(404, f"找不到映射规格：{name}")
    else:
        path = ""
        jobs_dir = _jobs_dir(sess)
        for fn in sorted(os.listdir(jobs_dir)):
            if not fn.endswith(".yaml"):
                continue
            p = os.path.join(jobs_dir, fn)
            try:
                with open(p, "r", encoding="utf-8") as f:
                    raw = __import__("yaml").safe_load(f) or {}
            except Exception:
                continue
            if "fields" in raw:
                path = p
                break
        if not path:
            return None, err(404, "没有映射规格（用户作业目录里带 fields 的配置）")
    try:
        return mp.load_mapping(path), None
    except Exception as e:
        return None, err(422, f"{type(e).__name__}: {e}")


def _mapping_detail(path: str) -> dict:
    """映射规格详情（编辑 / 回显用）：结构同 GET /mapping，外加连接名、描述、分片大小。"""
    spec = mp.load_mapping(path)
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    src = raw.get("source") or {}
    tgt = raw.get("target") or {}
    return {
        "name": spec.name,
        "description": raw.get("description") or "",
        "source_connection": src.get("connection") or "",
        "target_connection": tgt.get("connection") or "",
        "source_table": spec.source_table, "target_table": spec.target_table,
        "source_dsn": dg.mask_dsn(spec.source_dsn),
        "target_dsn": dg.mask_dsn(spec.target_dsn),
        "key": spec.key, "shard_column": spec.shard_column,
        "shard_size": spec.shard_size,
        "fields": [{
            "target": f.target, "kind": f.kind, "source": f.source,
            "const": f.const, "concat": f.concat, "sep": f.sep, "type": f.type,
            "code_map": f.code_map, "cast": f.cast, "not_null": f.not_null,
        } for f in spec.fields],
    }


@router.get("/mapping")
async def get_mapping(request: Request, job: str | None = None):
    sess, bad = _need(request)
    if bad:
        return bad
    spec, bad = _mapping_job(sess, job)
    if bad:
        return bad
    return _mapping_detail(spec.path)


@router.post("/mapping/validate")
async def mapping_validate(request: Request, job: str | None = None):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    spec, bad = _mapping_job(sess, job)
    if bad:
        return bad
    try:
        checks = mp.validate(spec)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    fails = [c for c in checks if c["level"] == "FAIL"]
    return {"checks": checks, "passed": not fails}


@router.post("/mapping/ddl")
async def mapping_ddl(request: Request, job: str | None = None, apply: int = 0):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    spec, bad = _mapping_job(sess, job)
    if bad:
        return bad
    try:
        stmts = spec.ddl()
    except Exception as e:
        return err(422, f"{type(e).__name__}: {e}")
    if not apply:
        return {"stmts": stmts, "applied": False, "target_table": spec.target_table}
    tgt = Db(spec.target_dsn)
    try:
        results = dbprobe.apply_ddl(tgt, stmts)
        dbprobe.raise_if_denied(results)
    except dbprobe.DdlPermissionError as e:
        return err(409, str(e))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()
    return {"stmts": stmts, "applied": True, "target_table": spec.target_table,
            "ddl": [{"object": r["object"], "kind": r["kind"], "status": r["status"]}
                    for r in results]}


@router.post("/mapping/sync")
async def mapping_sync(request: Request, job: str | None = None, reset: int = 0):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    spec, bad = _mapping_job(sess, job)
    if bad:
        return bad
    try:
        fails = [c for c in mp.validate(spec) if c["level"] == "FAIL"]
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    if fails:
        return err(422, "映射校验未通过：" + "；".join(f"{c['code']} {c['message']}" for c in fails))
    try:
        cfg = spec.to_job()
        cfg.owner = _uid(sess)                # v4.0.0：批次归属当前账号
        engine.init_all(cfg, create_source=False, force=bool(reset))
        spec.miss.clear()
        stats = engine.run(cfg, log=lambda *a, **k: None)
        res = rc.reconcile(cfg, batch_id=stats.get("batch_id"))
    except engine.JobBusy as e:
        return err(409, str(e))
    except dbprobe.DdlPermissionError as e:
        return err(409, str(e))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    return {"stats": stats, "recon_passed": res["passed"], "miss": dict(spec.miss or {})}

# ---------------- 标准表目录（两份 Word 采集目录）+ 映射设计器 ----------------
@router.get("/std-tables")
async def std_tables(request: Request):
    """标准表清单（来自 核心数据集 V1.3 / 全民健康采集目录 两份 Word，导入到 SYNCGUARD_HOME）."""
    sess, bad = _need(request)
    if bad:
        return bad
    return st.summarize(owner=_uid(sess))


@router.post("/std-tables/import")
async def import_std_table(request: Request, file: UploadFile = File(...)):
    """上传规则表（.docx / .xlsx / .csv / .txt 文本导出）→ 解析后并入标准表目录。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    name = os.path.basename(file.filename or "")
    if not name:
        return err(422, "缺少文件名")
    # v2.0.1：边读边记长度，超限立即停，不再把整个文件读进内存后才判大小。
    # 以前一个 500 MB 并发上传就能把单进程 uvicorn 的内存吃光。
    limit = 20 * 1024 * 1024
    try:
        chunks, total = [], 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                return err(413, "文件太大（上限 20 MB）")
            chunks.append(chunk)
        data = b"".join(chunks)
    except Exception as e:
        return err(400, f"读取上传文件失败：{type(e).__name__}: {e}")
    if not data:
        return err(422, "文件是空的")
    try:
        res = st.import_bytes(name, data, owner=_uid(sess))
    except ValueError as e:
        return err(422, str(e))
    except Exception as e:
        return err(422, f"解析失败：{type(e).__name__}: {e}")
    return {"ok": True, "imported": res["imported"], "rule_file": res.get("rule_file", ""),
            "summary": st.summarize(owner=_uid(sess))}


@router.delete("/std-tables/files/{name}")
async def delete_std_table_file(request: Request, name: str):
    """删除 rule_tables/ 里的一个规则表文件（它带来的标准表一并摘掉，目录里就看不到了）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    try:
        res = st.delete_rule_file(name, owner=_uid(sess))
    except ValueError as e:
        return err(422, str(e))
    except Exception as e:
        return err(500, f"删除规则表文件失败：{type(e).__name__}: {e}")
    if not res["existed"] and not res["removed_tables"]:
        return err(404, f"规则表文件不存在：{name}")
    return {"ok": True, **res, "summary": st.summarize(owner=_uid(sess))}


@router.get("/std-tables/{table}")
async def std_table_detail(request: Request, table: str):
    """某张标准表的字段清单（拖拽设计器的目标字段来源）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    t = st.get_table(table, owner=_uid(sess))
    if not t:
        return err(404, f"标准表不存在：{table}（先跑 python -m syncguard spec --do import）")
    return t


@router.post("/mappings/auto-match")
async def mappings_auto_match(request: Request):
    """按 字段名 / 中文名 相似度给每个目标字段挑候选源字段（规则 + 字符串相似度，不是训练模型）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    body = await request.json()
    src = body.get("source_fields")
    tgt = body.get("target_fields")
    if not isinstance(src, list) or not isinstance(tgt, list):
        return err(422, "source_fields / target_fields 必须是数组")
    return st.auto_match(src, tgt)


_MAP_FIELD_KINDS = ("source", "const", "concat")


def _build_mapping_cfg(body: dict, name: str, sess=None):
    """校验拖拽设计器提交的映射规格（与 mapping.load_mapping 的格式一致）。"""
    src = body.get("source") or {}
    tgt = body.get("target") or {}
    src_conn = str(src.get("connection") or "").strip()
    dst_conn = str(tgt.get("connection") or "").strip()
    for label, conn_name in (("源连接", src_conn), ("目标连接", dst_conn)):
        try:
            p_conn = cs.find(conn_name)
        except cs.ConnError as e:
            return None, err(422, f"{label}不存在：{conn_name or '未选择'}（{e}）")
        if _conn_hidden(sess, p_conn):   # v4.0.0：仅管理员可见的连接，非管理员按名引用也当不存在
            return None, err(404, f"找不到连接：{conn_name}")
    src_table = _norm_table(str(src.get("table") or "").strip())
    dst_table = _norm_table(str(tgt.get("table") or "").strip())
    for label, table in (("源表", src_table), ("目标表", dst_table)):
        if not table:
            return None, err(422, f"{label}不能为空")
        if not _TABLE_RE.match(table):
            return None, err(422, f"{label}名称不合法：{table}")

    raw_fields = body.get("fields")
    if not isinstance(raw_fields, list) or not raw_fields:
        return None, err(422, "至少配置一个字段映射")
    fields: list[dict] = []
    seen: set[str] = set()
    for i, f in enumerate(raw_fields):
        if not isinstance(f, dict):
            return None, err(422, f"fields[{i}] 必须是对象")
        target = str(f.get("target") or "").strip()
        if not _COLUMN_RE.match(target):
            return None, err(422, f"第 {i + 1} 个目标字段名不合法：{target or '(空)'}")
        if target in seen:
            return None, err(422, f"目标字段重复：{target}")
        seen.add(target)
        kinds = [k for k in _MAP_FIELD_KINDS
                 if f.get(k) is not None and f.get(k) != "" and f.get(k) != []]
        if len(kinds) != 1:
            return None, err(422, f"目标字段 {target}：source / const / concat 必须且只能写一个")
        type_name = str(f.get("type") or "text").strip()
        if type_name not in mp.ALLOWED_TYPES:
            return None, err(422, f"目标字段 {target} 的类型不支持：{type_name}"
                                    f"（可选：{' / '.join(mp.ALLOWED_TYPES)}）")
        item: dict = {"target": target, "type": type_name}
        if kinds[0] == "source":
            s = str(f.get("source") or "").strip()
            if not _COLUMN_RE.match(s):
                return None, err(422, f"目标字段 {target} 的源字段名不合法：{s or '(空)'}")
            item["source"] = s
        elif kinds[0] == "const":
            item["const"] = f.get("const")
        else:
            arr = f.get("concat")
            if not isinstance(arr, list) or not arr:
                return None, err(422, f"目标字段 {target}：concat 必须是非空数组")
            cols = [str(x).strip() for x in arr if str(x).strip()]
            if not cols or any(not _COLUMN_RE.match(c) for c in cols):
                return None, err(422, f"目标字段 {target}：concat 里的字段名不合法")
            item["concat"] = cols
            if f.get("sep"):
                item["sep"] = str(f.get("sep"))
        for flag in ("cast", "not_null"):
            if f.get(flag):
                item[flag] = True
        code_map = str(f.get("code_map") or "").strip()
        if code_map:
            item["code_map"] = code_map
        fields.append(item)

    key = _clean_list(body.get("key"))
    if not key:
        return None, err(422, "至少选择一个主键字段")
    if not set(key).issubset(set(seen)):
        return None, err(422, "主键必须属于已配置的目标字段")
    shard = body.get("shard") or {}
    shard_column = str(shard.get("column") or "row_id").strip()
    try:
        shard_size = int(shard.get("size") or 5000)
    except (TypeError, ValueError):
        return None, err(422, "分片大小必须是整数")
    if shard_size < 1 or shard_size > 10000000:
        return None, err(422, "分片大小需在 1 - 10000000 之间")
    bad_shard = _shard_type_problem(src_conn, src_table, shard_column)
    if bad_shard:
        return None, err(422, bad_shard)

    cfg = {
        "name": name,
        "description": str(body.get("description") or "").strip()[:500],
        "layer": "存储层",
        "source": {"connection": src_conn, "table": src_table},
        "target": {"connection": dst_conn, "table": dst_table},
        "key": key,
        "shard": {"column": shard_column, "size": shard_size},
        "page": {"size": 1000},
        "run_dir": _runs_dir(sess),
        "fields": fields,
    }
    return cfg, None


@router.post("/mappings")
async def create_mapping(request: Request):
    """在用户作业目录新建映射规格 YAML（拖拽设计器保存）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    name = str(body.get("name") or "").strip()
    if not _JOB_NAME_RE.match(name) or name in (".", ".."):
        return err(422, "映射名称需为 1-64 位中英文、数字、下划线或短横线")
    jobs_dir = _jobs_dir(sess)
    os.makedirs(jobs_dir, exist_ok=True)
    path = os.path.join(jobs_dir, f"{name}.yaml")
    if os.path.exists(path):
        return err(409, f"映射规格已存在：{name}")
    cfg, bad = _build_mapping_cfg(body, name, sess)
    if bad:
        return bad
    _write_job_yaml(path, cfg)
    try:
        mp.load_mapping(path)
    except ConfigError as e:
        os.remove(path)
        return err(422, f"映射规格校验失败：{e}")
    return JSONResponse({"mapping": _mapping_detail(path)}, status_code=201)


@router.put("/mappings/{name}")
async def update_mapping(request: Request, name: str):
    """修改已有映射规格（保留手写的 quality / page / commit 等键）。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    path = _job_file(name, sess)
    if not path:
        return err(404, f"找不到映射规格：{name}")
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    if "fields" not in raw:
        return err(422, "只有映射规格（带 fields 的配置）可以在这里修改")
    body = await request.json()
    cfg, bad = _build_mapping_cfg(body, name, sess)
    if bad:
        return bad
    merged = dict(raw)
    for k in ("description", "source", "target", "key", "shard", "fields"):
        merged[k] = cfg[k]
    merged.setdefault("page", cfg["page"])
    merged.setdefault("run_dir", cfg["run_dir"])
    merged["name"] = name
    _write_job_yaml(path, merged)
    try:
        mp.load_mapping(path)
    except ConfigError as e:
        # v2.0.1：校验失败要把文件恢复成修改之前的样子。
        # 以前只返回 422，坏配置已经落盘，下次读作业还会炸（并会把异常原文带回前端）。
        _write_job_yaml(path, raw)
        return err(422, f"映射规格校验失败：{e}")
    return {"mapping": _mapping_detail(path)}


# ---------------- 元数据管理（架构图：数据管理 / 元数据管理） ----------------
@router.get("/metadata/lineage")
async def metadata_lineage(request: Request):
    """表级血缘：源表 → 目标表（来自同步作业 / 映射规格 / 指标规则）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        return lin.collect(_jobs_dir(sess))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.get("/metadata/storage")
async def metadata_storage(request: Request, job: str | None = None):
    """数据存储周期分析：数仓目录快照里的存储用量与相邻快照增量（仅 PostgreSQL）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    tgt = Db(cfg.target_dsn)
    try:

        cat.ensure_catalog(tgt)
        rows = tgt.rows(
            "SELECT snap_id, taken_at, schema_name, table_name, row_estimate, total_bytes "
            "FROM ctl_catalog_snapshot ORDER BY taken_at")
        hist: dict[tuple, list] = {}
        for r in rows:
            hist.setdefault((r["schema_name"], r["table_name"]), []).append(r)
        tables = []
        for (schema, name), hs in hist.items():
            last = hs[-1]
            prev = hs[-2] if len(hs) > 1 else None
            rows_last = last["row_estimate"] or 0
            bytes_last = last["total_bytes"] or 0
            grow_rows = (rows_last - (prev["row_estimate"] or 0)) if prev else None
            grow_bytes = (bytes_last - (prev["total_bytes"] or 0)) if prev else None
            tables.append({
                "table": f"{schema}.{name}", "schema": schema, "name": name,
                "rows": rows_last, "bytes": bytes_last,
                "size": cat.pretty_bytes(bytes_last),
                "growth_rows": grow_rows,
                "growth_size": cat.pretty_bytes(grow_bytes) if grow_bytes is not None else None,
            })
        tables.sort(key=lambda x: -(x["bytes"] or 0))
        total_bytes = sum(t["bytes"] for t in tables)
        for t in tables:
            t["pct"] = round(t["bytes"] / total_bytes * 100, 1) if total_bytes else 0
        snaps = sorted({r["snap_id"] for r in rows})
        return {
            "job": cfg.name,
            "snapshot_count": len(snaps),
            "latest_at": str(rows[-1]["taken_at"]) if rows else None,
            "total_bytes": total_bytes, "total_size": cat.pretty_bytes(total_bytes),
            "total_rows": sum(t["rows"] for t in tables),
            "tables": tables,
        }
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    finally:
        tgt.close()


# ---------------- 数据分层（架构图：数据服务 / 数据层） ----------------
@router.get("/layers")
async def get_layers(request: Request):
    """数据分层：信息子层 → … → 接口层，各层表与作业（来自用户作业目录）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        return lay.collect(_jobs_dir(sess))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


# ---------------- 安全管理（架构图：数据管理 / 安全管理） ----------------
@router.get("/security")
async def get_security(request: Request, job: str | None = None):
    """字段分级分类（L1~L4）+ 脱敏样例（只给脱敏后的值，不返回原值）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    cols = list(cfg.columns or []) + list(cfg.tech_cols or [])
    items = sec.classify_columns(cols)
    summary = {lv: sum(1 for c in items if c["level"] == lv) for lv, _, _ in sec.LEVELS}
    try:
        samples = sec.masked_samples(cfg.target_dsn, cfg.target_table, items, limit=2)
    except Exception:
        samples = {}
    return {"job": cfg.name, "table": cfg.target_table,
            "levels": [{"code": c, "name": n, "desc": d} for c, n, d in sec.LEVELS],
            "columns": items, "summary": summary, "samples": samples}


@router.get("/quality/interface")
async def quality_interface(request: Request, job: str | None = None):
    """接口质量校验：对源端（接口层）表做体检（行数 / 主键 / 时间列 / 空值率）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    cfg, bad = _sync_job_cfg(sess, job)
    if bad:
        return bad
    try:
        return iface.check(cfg)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


# ---------------- 调度（架构图：获取层 / ETL 调度工具） ----------------
def _sched_jobs(sess=None) -> list[dict]:
    """当前账号作业目录下的同步作业（排除映射规格与指标作业）。"""
    jobs_dir = _jobs_dir(sess)
    out = []
    if not os.path.isdir(jobs_dir):
        return out
    for fn in sorted(os.listdir(jobs_dir)):
        if not fn.endswith(".yaml"):
            continue
        path = os.path.join(jobs_dir, fn)
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = __import__("yaml").safe_load(f) or {}
        except Exception:
            continue
        if "fields" in raw:
            continue
        out.append({"name": os.path.splitext(fn)[0],
                    "description": raw.get("description") or ""})
    return out


@router.get("/schedules")
async def list_schedules_api(request: Request):
    """同步作业 + 调度配置（cron / 下次运行 / 最近运行）+ 最近调度运行记录。"""
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        owner = _uid(sess)
        sched = {s["name"]: s for s in sch.list_schedules(owner=owner)}
        jobs = []
        for j in _sched_jobs(sess):
            j["schedule"] = sched.get(j["name"])
            jobs.append(j)
        return {"jobs": jobs, "runs": sch.recent_runs(20, owner=owner)}
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.post("/schedules/run-due")
async def schedules_run_due(request: Request):
    """手动触发一次「检查到期调度并运行」。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    try:
        return {"ran": sch.run_due(_jobs_dir(sess), owner=_uid(sess))}
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.post("/schedules/{name}")
async def set_schedule_api(request: Request, name: str):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    if not _job_file(name, sess):
        return err(404, f"找不到作业：{name}")
    body = await request.json()
    cron = (body.get("cron") or "").strip()
    if not cron:
        return err(422, "缺少 cron")
    try:
        return sch.set_schedule(name, cron, bool(body.get("enabled", True)), owner=_uid(sess))
    except sch.CronError as e:
        return err(422, str(e))


@router.delete("/schedules/{name}")
async def delete_schedule_api(request: Request, name: str):
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    if not sch.remove_schedule(name, owner=_uid(sess)):
        return err(404, f"没有这个调度：{name}")
    return {"ok": True}


# ---------------- 开发工作台（用户布局：工作流改名 + 节点拖拽位置） ----------------
_STUDIO_FILE = "studio.json"


def _studio_key(sess) -> str:
    """v4.0.0：工作台布局按账号隔离（SYNCGUARD_HOME/users/<账号>/studio.json）。"""
    return workspace.state_key(_uid(sess), _STUDIO_FILE)


def _studio_doc(sess) -> dict:
    doc = localstore.read_json(_studio_key(sess), {}) or {}
    if not isinstance(doc, dict):
        doc = {}
    flows = doc.get("flows") if isinstance(doc.get("flows"), dict) else {}
    positions = doc.get("positions") if isinstance(doc.get("positions"), dict) else {}
    custom = doc.get("customFlows") if isinstance(doc.get("customFlows"), list) else []
    return {"flows": flows, "positions": positions, "customFlows": custom}


@router.get("/studio")
async def get_studio_layout(request: Request):
    """开发工作台布局：flows = 工作流 id → 自定义名字；positions = 作业 → {x, y}（存 SYNCGUARD_HOME/studio.json）。"""
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        return _studio_doc(sess)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.put("/studio")
async def put_studio_layout(request: Request):
    """保存工作台布局（operator + CSRF，浅合并）：flows 传空串 = 恢复默认名字；positions 传 null = 恢复自动布局。"""
    sess, bad = _need(request, "operator")
    if bad:
        return bad
    bad = _need_csrf(request)
    if bad:
        return bad
    body = await request.json()
    if not isinstance(body, dict):
        return err(422, "请求体必须是 JSON 对象")
    flows, positions = body.get("flows"), body.get("positions")
    if flows is not None and not isinstance(flows, dict):
        return err(422, "flows 必须是 {工作流 id: 名字}")
    if positions is not None and not isinstance(positions, dict):
        return err(422, "positions 必须是 {作业: {x, y} 或 null}")
    custom_flows = body.get("customFlows")
    if custom_flows is not None and not isinstance(custom_flows, list):
        return err(422, "customFlows 必须是 [{id, name, jobs}]")

    def apply(doc: dict) -> dict:
        if not isinstance(doc, dict):
            doc = {}
        cur_flows = dict(doc.get("flows") or {})
        cur_pos = dict(doc.get("positions") or {})
        for k, v in (flows or {}).items():
            nm = str(v or "").strip()[:60]
            if nm:
                cur_flows[str(k)] = nm
            else:
                cur_flows.pop(str(k), None)     # 空名字 = 恢复默认名字
        for k, v in (positions or {}).items():
            if v is None:
                cur_pos.pop(str(k), None)       # null = 恢复自动布局
            elif isinstance(v, dict):
                try:
                    cur_pos[str(k)] = {"x": int(round(float(v["x"]))), "y": int(round(float(v["y"])))}
                except (KeyError, TypeError, ValueError):
                    continue
        if custom_flows is not None:
            cleaned = []
            for it in custom_flows:
                if not isinstance(it, dict):
                    continue
                cid = str(it.get("id") or "").strip()
                nm = str(it.get("name") or "").strip()[:60]
                jobs = [str(j) for j in (it.get("jobs") or []) if str(j).strip()]
                if cid and nm:
                    cleaned.append({"id": cid, "name": nm, "jobs": jobs})
            doc["customFlows"] = cleaned
        doc["flows"] = cur_flows
        doc["positions"] = cur_pos
        return doc

    try:
        doc = localstore.update_json(_studio_key(sess), {}, apply)
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    return {"flows": doc.get("flows") or {}, "positions": doc.get("positions") or {},
            "customFlows": doc.get("customFlows") or []}
