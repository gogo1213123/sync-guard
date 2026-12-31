"""v1.7.0 异步任务队列 API（供 /app 的任务队列页与作业页调用）。

- GET  /api/v1/tasks                  任务列表（viewer 即可；不含大字段 log）
- GET  /api/v1/tasks/{task_id}        任务详情（含 log）；不存在 404
- POST /api/v1/jobs/{name}/run-async  提交异步作业（operator+，需 CSRF）→ 202 {"task_id": ...}

本模块自带 APIRouter；由 webapp/app.py 统一 include（与 api_v1 同前缀 /api/v1）。
JOBS_DIR 做成模块级常量，方便测试 monkeypatch。
"""
from __future__ import annotations

import os

import yaml
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from syncguard import jobstore, taskq
from webapp.api_v1 import _need, _need_csrf, _uid, err

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS_DIR = jobstore.user_jobs_dir()
_DEFAULT_JOBS_DIR = JOBS_DIR          # v4.0.0：测试 monkeypatch 了 JOBS_DIR 就沿用那个目录

router = APIRouter(prefix="/api/v1")


def _jobs_dir(sess=None) -> str:
    """当前账号的作业目录：SYNCGUARD_HOME/users/<账号>/jobs（v4.0.0 账号隔离）。"""
    if JOBS_DIR != _DEFAULT_JOBS_DIR:
        return JOBS_DIR
    if not sess:
        return JOBS_DIR
    return jobstore.jobs_dir_for(_uid(sess))


def _job_file(name: str, sess=None) -> str:
    """按名称找**当前账号**作业目录下的 {name}.yaml；禁止路径穿越（逻辑同 api_v1._job_file）。

    v2.0.1：改成 listdir 精确匹配，跟 api_v1 用同一套白名单；不再把用户输入拼成路径
    后只查黑名单 —— Windows 下 `:`、结尾空格/点等畸形名能绕过，含 NUL 还会抛 ValueError。
    """
    if not name:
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


@router.get("/tasks")
async def list_tasks(request: Request, limit: int = 20):
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        return {"items": taskq.list_tasks(limit, owner=_uid(sess))}
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.get("/tasks/{task_id}")
async def get_task(request: Request, task_id: str):
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        task = taskq.get_task(task_id, owner=_uid(sess))
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")
    if not task:
        return err(404, f"找不到任务：{task_id}")
    return {"task": task}


@router.post("/jobs/{name}/run-async")
async def run_job_async(request: Request, name: str):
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
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except Exception as e:
        return err(422, f"作业配置无法解析：{type(e).__name__}: {e}")
    if "fields" in raw:
        return err(422, "这是映射规格，请用 map 命令执行（映射页在 v0.8 提供）")
    try:
        task_id = taskq.submit(name, _jobs_dir(sess), owner=_uid(sess))
    except taskq.TaskQueueFull as e:
        # v2.0.1：队列满 → 429（原先兜底成 500，前端只会显示「提交任务失败」）
        return err(429, str(e))
    except Exception as e:
        return err(500, f"提交任务失败：{type(e).__name__}: {e}")
    return JSONResponse({"task_id": task_id}, status_code=202)