"""sync-guard 可视化看板（FastAPI 版）。

界面只是调用方：所有业务逻辑仍在 syncguard 包里。
启动：python run_web.py   然后打开 http://127.0.0.1:5000
交互文档：http://127.0.0.1:5000/docs
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import mimetypes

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

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from syncguard import auth
from syncguard import catalog, control, engine, quality, standards
from syncguard import metrics as mx
from syncguard import reconcile as rc
from syncguard.config import load_job
from syncguard.db import Db
from syncguard.extract import plan_shards
from syncguard.simulator import generate
from webapp.api_v1 import router as api_v1_router

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.dirname(os.path.abspath(__file__))
def job_path() -> str:
    """作业配置路径：调用时读取环境变量，测试/运行期改环境能立即生效。"""
    return os.environ.get("SYNCGUARD_JOB", os.path.join(ROOT, "jobs", "outpatient_diag_pg.yaml"))

app = FastAPI(title="sync-guard", description="医疗数据同步可靠性保障平台", version="0.7.1")
app.mount("/static", StaticFiles(directory=os.path.join(BASE, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE, "templates"))

# ---------------- SPA（Vue，构建产物） ----------------
SPA_DIR = os.path.join(BASE, "static", "app")
SPA_INDEX = os.path.join(SPA_DIR, "index.html")
os.makedirs(os.path.join(SPA_DIR, "assets"), exist_ok=True)   # 未构建时也能启动

app.include_router(api_v1_router)
class NoCacheStaticFiles(StaticFiles):
    """前端资源一律不缓存。

    本机开发工具没必要做长缓存；而一旦浏览器缓存了错误的响应（例如 .js 被当成
    text/plain 时），后续即使服务端修好，也只会拿到 304 继续用坏副本。
    """

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-store"
        return resp


app.mount("/app/assets", NoCacheStaticFiles(directory=os.path.join(SPA_DIR, "assets")), name="spa-assets")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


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
            "<p>运行 <code>scripts/build_web.ps1</code>（或 webapp/frontend 下 npm ci &amp;&amp; npm run build）</p>"
            "<p>旧版界面仍可用：<a href='/'>返回</a></p>",
            status_code=503)
    # index.html 不缓存，并给资源 URL 加版本号：
    # 1) 保证 HTML 不会是旧的；2) 版本变了资源 URL 就变，能绕过坏缓存（如 MIME 修复前的副本）
    with open(SPA_INDEX, "r", encoding="utf-8") as f:
        html = f.read()
    ver = __import__("syncguard").__version__
    html = re.sub(r'(/app/assets/[^"\')\s]+)', lambda m: f"{m.group(1)}?v={ver}", html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})

# ---------------- 登录守卫（v0.6.0） ----------------
PUBLIC_PATHS = ("/login", "/healthz", "/api/v1/auth/login", "/favicon.ico")
PUBLIC_PREFIXES = ("/static", "/app", "/.well-known")


@app.middleware("http")
async def auth_guard(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return await call_next(request)
    sess = auth.verify_session(request.cookies.get(auth.COOKIE_NAME))
    if not sess:
        if path.startswith("/api/"):
            return JSONResponse({"error": "unauthorized", "login": "/login"}, status_code=401)
        return RedirectResponse(f"/login?next={path}", status_code=303)
    request.state.user = sess
    if path.startswith("/action/") and request.method == "POST" and not auth.can(sess["role"], "operator"):
        return back(request, "只读账号不能执行写操作", False)
    return await call_next(request)



def _fmt(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v if v is not None else "-"


templates.env.filters["dt"] = _fmt


# ---------- 工具 ----------
def cfg():
    return load_job(job_path())


def _count_or_none(db, table: str):
    """表还不存在时返回 None（新装/空库），而不是抛异常把首页打成 500。"""
    try:
        return db.scalar(f"SELECT COUNT(*) FROM {table}") or 0
    except Exception:
        return None

def open_dbs(c=None):
    c = c or cfg()
    return c, Db(c.source_dsn), Db(c.target_dsn)


def page(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    ctx.setdefault("request", request)
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def back(request: Request, msg: str, ok: bool = True) -> RedirectResponse:
    url = str(request.url_for("index")) + "?" + urlencode({"msg": msg, "ok": 1 if ok else 0})
    return RedirectResponse(url=url, status_code=303)   # 303：POST 之后改用 GET


# ---------------- 登录 / 登出 / 健康检查 ----------------
@app.get("/healthz")
def healthz():
    return JSONResponse({"ok": True, "version": __import__("syncguard").__version__})


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/"):
    return page(request, "login.html", next=next, error=None)


@app.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...),
                 next: str = Form("/")):
    user = auth.verify_login(username, password)
    if not user:
        return page(request, "login.html", next=next,
                    error="用户名或密码错误（账号由管理员创建，不能自行注册）", status_code=401)
    target = next if next.startswith("/") and not next.startswith("//") else "/"
    resp = RedirectResponse(target, status_code=303)
    resp.set_cookie(auth.COOKIE_NAME, auth.sign_session(user["username"], user["role"]),
                    httponly=True, samesite="lax", max_age=8 * 3600, path="/")
    return resp


@app.post("/logout")
def logout(request: Request):
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


# ---------- 页面 ----------
@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    try:
        c, src, tgt = open_dbs()
        control.ensure_control(tgt)
        src_rows = _count_or_none(src, c.source_table)
        tgt_rows = _count_or_none(tgt, c.target_table)
        ready = src_rows is not None and tgt_rows is not None
        src_rows = src_rows or 0
        tgt_rows = tgt_rows or 0
        batches = tgt.rows("SELECT * FROM ctl_batch ORDER BY started_at DESC LIMIT 20")
        for b in batches:
            sm = control.shard_summary(tgt, b["batch_id"])
            b["shards_committed"] = sm.get("committed", 0)
            b["shards_total"] = sm.get("total", 0)
            b["rows_written"] = sm.get("rows_written", 0)
            b["started_at"] = _fmt(b["started_at"])
            b["finished_at"] = _fmt(b["finished_at"])
        latest = batches[0] if batches else None
        passed = None
        if latest:
            recon_rows = tgt.rows(
                "SELECT layer, status FROM ctl_recon WHERE batch_id=?", (latest["batch_id"],))
            if recon_rows:
                passed = all(r["status"] != "FAIL" for r in recon_rows)
        return page(request, "index.html", src_rows=src_rows, tgt_rows=tgt_rows,
                    batches=batches, latest=latest, passed=passed, ready=ready,
                    src_table=c.source_table, tgt_table=c.target_table, job=c.name)
    except Exception as e:
        return page(request, "error.html", status_code=500, title="无法连接数据库",
                    detail=f"{type(e).__name__}: {e}",
                    hint="确认 PostgreSQL 已启动，且 PGPASSWORD / SYNCGUARD_PG_* 环境变量已设置。")


@app.get("/batch/{batch_id}", response_class=HTMLResponse)
def batch_detail(request: Request, batch_id: str):
    c, src, tgt = open_dbs()
    b = control.get_batch(tgt, batch_id)
    if not b:
        return page(request, "error.html", status_code=404, title="批次不存在", detail=batch_id)
    shards = control.list_shards(tgt, batch_id)
    maxw = max([s["rows_written"] or 0 for s in shards] + [1])
    for s in shards:
        s["pct"] = round((s["rows_written"] or 0) / maxw * 100, 1)
        s["started_at"] = _fmt(s["started_at"])
        s["data_at"] = _fmt(s["data_at"])
        s["finished_at"] = _fmt(s["finished_at"])
    recon = tgt.rows("SELECT * FROM ctl_recon WHERE batch_id=? ORDER BY layer", (batch_id,))
    audit = control.read_audit(tgt, batch_id, 30)
    for a in audit:
        a["ts"] = _fmt(a["ts"])
    b["started_at"] = _fmt(b["started_at"])
    b["finished_at"] = _fmt(b["finished_at"])
    return page(request, "batch.html", b=b, shards=shards, recon=recon, audit=audit,
                metrics=mx.batch_metrics(tgt, batch_id),
                passed=all(r["status"] != "FAIL" for r in recon) if recon else None)


# ---------- 操作 ----------
@app.post("/action/gen")
def action_gen(request: Request, rows: int = Form(30000), seed: int = Form(42),
               dirty: float = Form(0.01)):
    try:
        c, src, _ = open_dbs()
        src.execute(f"DELETE FROM {c.source_table}")
        n = generate(src, c.source_table, rows, seed, dirty=dirty)
        extra = f"，其中约 {dirty * 100:.0f}% 注入了非国标码值" if dirty > 0 else "，全部为国标码值"
        return back(request, f"已生成 {n} 行到源表 {c.source_table}{extra}")
    except Exception as e:
        return back(request, f"生成失败：{type(e).__name__}: {e}", False)


@app.post("/action/run")
def action_run(request: Request):
    try:
        c, _, _ = open_dbs()
        st = engine.run(c, log=lambda *a: None)
        return back(request, f"同步完成，批次 {st['batch_id']}，写入 {st['written']} 行")
    except Exception as e:
        return back(request, f"同步失败：{type(e).__name__}: {e}", False)


@app.post("/action/crash")
def action_crash(request: Request):
    c, src, _ = open_dbs()
    total = len(plan_shards(src, c))
    if total == 0:
        return back(request, "源表为空，先生成数据", False)
    shard = max(1, min(3, total))
    try:
        engine.run(c, fault="crash", fault_shard=shard, log=lambda *a: None)
        return back(request, "没有触发崩溃（配置异常）", False)
    except engine.InjectedCrash as e:
        return back(request, f"已注入崩溃（共 {total} 个分片，崩在第 {shard} 个）：{e}。点「恢复未完成批次」继续。", False)
    except Exception as e:
        return back(request, f"崩溃注入失败：{type(e).__name__}: {e}", False)


@app.post("/action/resume")
def action_resume(request: Request):
    try:
        c, _, tgt = open_dbs()
        rows = tgt.rows("SELECT * FROM ctl_batch WHERE status IN ('running','failed') "
                        "ORDER BY started_at DESC LIMIT 1")
        if not rows:
            return back(request, "没有未完成的批次", False)
        bid = rows[0]["batch_id"]
        st = engine.run(c, batch_id=bid, log=lambda *a: None)
        return back(request, f"批次 {bid} 已恢复：重读 {st['read']} 行、跳过 {st['skipped_shards']} 个已完成分片")
    except Exception as e:
        return back(request, f"恢复失败：{type(e).__name__}: {e}", False)


@app.post("/action/reconcile")
def action_reconcile(request: Request):
    try:
        c, _, _ = open_dbs()
        res = rc.reconcile(c)
        failed = [l["layer"] for l in res["layers"] if l["status"] == "FAIL"]
        if res["passed"]:
            return back(request, f"对账通过（批次 {res['batch_id']}）")
        return back(request, f"对账不通过：{', '.join(failed)}", False)
    except Exception as e:
        return back(request, f"对账失败：{type(e).__name__}: {e}", False)


@app.post("/action/rollback/{batch_id}")
def action_rollback(request: Request, batch_id: str):
    try:
        c, _, _ = open_dbs()
        res = engine.rollback(c, batch_id)
        return back(request, f"已回滚批次 {batch_id}：删除 {res['deleted']} 行，"
                             f"还原 {res['restored']} 行，冲突跳过 {res['conflicts']} 行")
    except Exception as e:
        return back(request, f"回滚失败：{type(e).__name__}: {e}", False)


@app.post("/action/clear")
def action_clear(request: Request):
    try:
        c, src, tgt = open_dbs()
        with tgt.transaction():
            tgt.execute(f"DELETE FROM {c.target_table}")
            for t in ("ctl_batch", "ctl_shard", "ctl_audit", "ctl_recon"):
                tgt.execute(f"DELETE FROM {t}")
        src.execute(f"DELETE FROM {c.source_table}")
        return back(request, "两个库的数据已清空（表结构、索引、注释保留）")
    except Exception as e:
        return back(request, f"清空失败：{type(e).__name__}: {e}", False)


# ---------- 数仓目录 ----------
@app.get("/catalog", response_class=HTMLResponse)
def catalog_page(request: Request):
    _, _, tgt = open_dbs()
    catalog.ensure_catalog(tgt)
    tables = catalog.scan(tgt)
    for t in tables:
        t["size"] = catalog.pretty_bytes(t["total_bytes"])
    latest = catalog.latest_snapshot(tgt)
    if latest:
        latest["taken_at"] = _fmt(latest["taken_at"])
    drift = catalog.recent_drift(tgt, 20)
    for x in drift:
        x["detected_at"] = _fmt(x["detected_at"])
    total_cols = sum(t["column_count"] for t in tables) or 1
    commented = sum(t["commented_columns"] for t in tables)
    return page(request, "catalog.html", tables=tables, latest=latest, drift=drift,
                total_cols=total_cols, commented=commented,
                coverage=round(commented / total_cols * 100))


@app.post("/action/catalog")
def action_catalog(request: Request):
    try:
        _, _, tgt = open_dbs()
        r = catalog.take_snapshot(tgt)
        if r["first_snapshot"]:
            return back(request, f"已建立首个快照（{r['tables']} 张表）。再点一次会做结构比对。")
        if r["drift"] == 0:
            return back(request, f"快照完成：{r['tables']} 张表，未发现结构变更")
        return back(request, f"快照完成：发现 {r['drift']} 处结构变更，见目录页顶部告警", False)
    except Exception as e:
        return back(request, f"快照失败：{type(e).__name__}: {e}", False)


@app.get("/catalog/{schema}/{table}", response_class=HTMLResponse)
def table_detail(request: Request, schema: str, table: str):
    _, _, tgt = open_dbs()
    found = {f'{x["schema"]}.{x["table"]}': x for x in catalog.scan(tgt)}
    key = f"{schema}.{table}"
    if key not in found:
        return page(request, "error.html", status_code=404, title="表不存在", detail=key)
    t = found[key]
    t["size"] = catalog.pretty_bytes(t["total_bytes"])
    rows = catalog.exact_row_count(tgt, schema, table)
    idx = catalog.indexes(tgt, schema, table)
    return page(request, "table.html", t=t, rows=rows, indexes=idx)


# ---------- 数据标准 ----------
@app.get("/standards", response_class=HTMLResponse)
def standards_page(request: Request):
    _, _, tgt = open_dbs()
    standards.ensure_standards(tgt)
    sets = tgt.rows("SELECT * FROM std_code_set ORDER BY set_code")
    for st in sets:
        st["codes"] = tgt.rows(
            "SELECT code, name, note FROM std_code_item WHERE set_code=? ORDER BY sort_no",
            (st["set_code"],))
    rep = standards.check_report(tgt, cfg().target_table)
    n_codes = sum(len(st["codes"]) for st in sets)
    return page(request, "standards.html", sets=sets, rep=rep, n_codes=n_codes,
                fields=rep["fields"], cov=rep["coverage"])


@app.get("/quality", response_class=HTMLResponse)
def quality_page(request: Request):
    c = cfg()
    res = quality.check(c, write=False)
    return page(request, "quality.html", res=res)


@app.post("/action/quality")
def action_quality(request: Request):
    try:
        c = cfg()
        res = quality.check(c)
        s = res["summary"]
        if res["passed"] is None:
            return back(request, f"未配置质量规则：{res['message']}", False)
        return back(request, f"质量检查完成：PASS {s['pass']} / WARN {s['warn']} / FAIL {s['fail']}")
    except Exception as e:
        return back(request, f"质量检查失败：{type(e).__name__}: {e}", False)


@app.post("/action/std/seed")
def action_std_seed(request: Request):
    try:
        _, _, tgt = open_dbs()
        n = standards.seed_standards(tgt)
        ok = standards.ensure_std_view(tgt, cfg().target_table, cfg().tech_columns)
        tail = f"，标准视图 {standards.STD_VIEW} 已刷新" if ok else ""
        return back(request, f"码表已写入：{len(standards.CODE_SETS)} 张 / {n} 条码值{tail}")
    except Exception as e:
        return back(request, f"写入码表失败：{type(e).__name__}: {e}", False)


@app.post("/action/std/check")
def action_std_check(request: Request):
    try:
        c, _, tgt = open_dbs()
        rep = standards.check_report(tgt, c.target_table)
        if rep["fail"]:
            return back(request, f"码表校验不通过：{rep['fail']} 个字段存在非国标码值，"
                                 f"未命中率 {rep['unmatched_pct']}%", False)
        if rep["warn"]:
            return back(request, f"校验完成：{rep['pass']} 个字段通过，"
                                 f"{rep['warn']} 个字段的标准待核对（只统计不判定）")
        return back(request, f"码表校验通过：{rep['pass']} 个字段全部命中标准码值")
    except Exception as e:
        return back(request, f"码表校验失败：{type(e).__name__}: {e}", False)


# ---------- JSON 接口 ----------
@app.get("/api/batches")
def api_batches():
    _, _, tgt = open_dbs()
    rows = tgt.rows("SELECT batch_id, job, status, total_shards, started_at, finished_at "
                    "FROM ctl_batch ORDER BY started_at DESC LIMIT 50")
    return JSONResponse([{k: _fmt(v) for k, v in r.items()} for r in rows])


@app.get("/api/standards")
def api_standards():
    _, _, tgt = open_dbs()
    rep = standards.check_report(tgt, cfg().target_table)
    return JSONResponse(rep)


@app.get("/api/health")
def api_health():
    c, src, tgt = open_dbs()
    return JSONResponse({
        "job": c.name,
        "source_rows": src.scalar(f"SELECT COUNT(*) FROM {c.source_table}"),
        "target_rows": tgt.scalar(f"SELECT COUNT(*) FROM {c.target_table}"),
    })


# ---------- 兜底错误页 ----------
@app.exception_handler(Exception)
def on_error(request: Request, exc: Exception):
    return page(request, "error.html", status_code=500, title="出错了",
                detail=f"{type(exc).__name__}: {exc}", hint="详见服务端控制台输出。")
