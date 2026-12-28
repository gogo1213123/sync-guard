"""sync-guard Web 入口：一套界面（Vue SPA 挂在 /app）+ 一套数据接口（/api/v1/*）。

v0.7.3 起移除了旧 Jinja 页面（同步看板 / 批次详情 / 数仓目录 / 数据标准 / 数据质量）
以及它们背后的 /action/* 表单接口。这些**能力**仍在 syncguard 包里，命令行照常可用：

    python -m syncguard status / quality / catalog ...

界面入口在 SPA 侧以「建设中」占位，补齐后不再需要第二套模板。
"""
from __future__ import annotations

import logging
import mimetypes
import os
import re

# Windows 注册表里 .js 常被登记成 text/plain，Python mimetypes 会沿用它，
# 导致浏览器拒绝执行 <script type="module">（白屏）。这里强制纠正。
for _ext, _mime in {
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".wasm": "application/wasm",
}.items():
    mimetypes.add_type(_mime, _ext)

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

import syncguard
from syncguard import auth
from syncguard import dbprobe
from webapp.api_v1 import router as api_v1_router
from webapp.api_users import router as api_users_router
from webapp.api_tasks import router as api_tasks_router
from webapp.api_reports import router as api_reports_router

BASE = os.path.dirname(os.path.abspath(__file__))
SPA_DIR = os.path.join(BASE, "static", "app")
SPA_INDEX = os.path.join(SPA_DIR, "index.html")
LOGIN_PAGE = "/app/login"

app = FastAPI(title="sync-guard", description="医疗数据同步可靠性保障平台",
              version=syncguard.__version__)
os.makedirs(os.path.join(SPA_DIR, "assets"), exist_ok=True)   # 未构建时也能启动


class NoCacheStaticFiles(StaticFiles):
    """前端资源一律不缓存。

    本机开发工具没必要做长缓存；而一旦浏览器缓存了错误的响应（例如 .js 被当成
    text/plain 时），后续即使服务端修好，也只会拿到 304 继续用坏副本。
    """

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-store"
        return resp


app.mount("/static", StaticFiles(directory=os.path.join(BASE, "static")), name="static")
app.mount("/app/assets", NoCacheStaticFiles(directory=os.path.join(SPA_DIR, "assets")), name="spa-assets")
app.include_router(api_v1_router)
app.include_router(api_users_router)
app.include_router(api_tasks_router)
app.include_router(api_reports_router)

# ---------------- 登录守卫 ----------------
PUBLIC_PATHS = ("/", "/healthz", "/api/v1/auth/login", "/favicon.ico")
PUBLIC_PREFIXES = ("/static", "/app", "/.well-known")


@app.middleware("http")
async def auth_guard(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return await call_next(request)
    sess = auth.verify_session(request.cookies.get(auth.COOKIE_NAME))
    if not sess:
        if path.startswith("/api/"):
            return JSONResponse({"error": "unauthorized", "login": LOGIN_PAGE}, status_code=401)
        return RedirectResponse(f"{LOGIN_PAGE}?next={path}", status_code=303)
    request.state.user = sess
    return await call_next(request)


# ---------------- 入口 ----------------
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/", include_in_schema=False)
def index():
    """根路径直接进新版界面。"""
    return RedirectResponse("/app/", status_code=307)


@app.get("/app", include_in_schema=False)
def spa_root():
    """没有结尾斜杠时重定向：Vue Router 的 base 是 /app/，少了斜杠会白屏。"""
    return RedirectResponse("/app/", status_code=307)


@app.get("/app/{path:path}", include_in_schema=False)
def spa(path: str = ""):
    """SPA 路由回退：所有 /app/* 都交给前端路由处理。"""
    if not os.path.exists(SPA_INDEX):
        return HTMLResponse(
            "<h2>前端尚未构建</h2>"
            "<p>运行 <code>scripts/build_web.ps1</code>（或 webapp/frontend 下 npm ci &amp;&amp; npm run build）</p>",
            status_code=503)
    # index.html 不缓存，并给资源 URL 加版本号：
    # 1) 保证 HTML 不会是旧的；2) 版本变了资源 URL 就变，能绕过坏缓存（如 MIME 修复前的副本）
    with open(SPA_INDEX, "r", encoding="utf-8") as f:
        html = f.read()
    html = re.sub(r'(/app/assets/[^"\')\s]+)', lambda m: f"{m.group(1)}?v={syncguard.__version__}", html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/healthz")
def healthz():
    return JSONResponse({"ok": True, "version": syncguard.__version__})


@app.exception_handler(RequestValidationError)
def on_validation_error(request: Request, exc: RequestValidationError):
    """FastAPI 默认 422 是 {"detail": [...]}；这里统一成 {error, detail}。"""
    return JSONResponse(
        {"error": "请求参数不合法", "detail": jsonable_encoder(exc.errors())},
        status_code=422,
    )


@app.exception_handler(dbprobe.DdlPermissionError)
def on_ddl_permission(request: Request, exc: dbprobe.DdlPermissionError):
    """DDL 缺权限（多半是表不是当前账号建的）：409 + 能照着做的提示（属主是谁 / 让谁跑哪条 SQL）。"""
    return JSONResponse({"error": str(exc), "detail": {"type": "DdlPermissionError"}},
                        status_code=409)


@app.exception_handler(Exception)
def on_error(request: Request, exc: Exception):
    # v2.0.1：异常原文只进服务端日志，不再回给调用方。
    # 以前直接把 str(exc) 写进响应：viewer 能从 YAML 解析报错里拿到 SYNCGUARD_HOME 绝对路径，
    # 从 DbError / ConfigError 里拿到库地址、DSN 原文与表结构（绕过 mask_dsn）。
    # 响应只保留异常类型名（够定位），细节留在日志里。
    logging.getLogger("syncguard").warning(
        "未处理异常 %s %s：%s: %s", request.method, request.url.path,
        type(exc).__name__, exc, exc_info=True)
    return JSONResponse(
        {"error": "内部错误", "detail": f"服务端处理失败（{type(exc).__name__}），详见服务端日志"},
        status_code=500)
