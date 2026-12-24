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
from webapp.api_v1 import _need, _need_csrf, err

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS_DIR = jobstore.user_jobs_dir()

router = APIRouter(prefix="/api/v1")


def _job_file(name: str) -> str:
    """按名称找用户作业目录下的 {name}.yaml；禁止路径穿越（逻辑同 api_v1._job_file）。"""
    if not name or "/" in name or "\\" in name or ".." in name:
        return ""
    path = os.path.join(JOBS_DIR, f"{name}.yaml")
    return path if os.path.isfile(path) else ""


@router.get("/tasks")
async def list_tasks(request: Request, limit: int = 20):
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        return {"items": taskq.list_tasks(limit)}
    except Exception as e:
        return err(502, f"{type(e).__name__}: {e}")


@router.get("/tasks/{task_id}")
async def get_task(request: Request, task_id: str):
    sess, bad = _need(request)
    if bad:
        return bad
    try:
        task = taskq.get_task(task_id)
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
    path = _job_file(name)
    if not path:
        return err(404, f"找不到作业：{name}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except Exception as e:
        return err(422, f"作业配置无法解析：{type(e).__name__}: {e}")
    if raw.get("kind") == "indicator":
        return err(422, "这是指标作业，请到「指标开发」页操作")
    if "fields" in raw:
        return err(422, "这是映射规格，请用 map 命令执行（映射页在 v0.8 提供）")
    try:
        task_id = taskq.submit(name, JOBS_DIR)
    except Exception as e:
        return err(500, f"提交任务失败：{type(e).__name__}: {e}")
    return JSONResponse({"task_id": task_id}, status_code=202)