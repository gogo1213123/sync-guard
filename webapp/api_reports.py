"""数据报表 API（v1.8.0 BI 报表雏形）。

- GET /api/v1/reports               → {"items": [{name, title, description}]}（viewer 可读）
- GET /api/v1/reports/{name}?limit= → {"report": {name, title, description, columns, rows}}

报表定义在 <repo>/reports/*.yaml；校验、白名单拼 SQL、执行都在 syncguard.report，
本模块只做鉴权、错误码映射（未知 name → 404，路径穿越 / 非法参数 → 400）。
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Request

from syncguard import report as rpt
from webapp.api_v1 import _need, err

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS_DIR = os.path.join(ROOT, "reports")   # 测试里 monkeypatch 这个常量

router = APIRouter(prefix="/api/v1")


@router.get("/reports")
def list_reports(request: Request):
    """报表清单（viewer 及以上可读）。"""
    _, deny = _need(request)
    if deny:
        return deny
    try:
        items = rpt.list_reports(REPORTS_DIR)
    except rpt.ReportError as e:
        return err(400, str(e))
    return {"items": items}


@router.get("/reports/{name}")
def run_report(name: str, request: Request, limit: str | None = None):
    """执行报表。未知 name → 404；路径穿越 / 非法 limit → 400。

    limit 按字符串收下，交给 syncguard.report._coerce_limit 校验并转换
    （非整数 / <= 0 → ReportError → 400），避免 FastAPI 默认 422 打破统一错误 JSON。
    """
    _, deny = _need(request)
    if deny:
        return deny
    try:
        data = rpt.run_report(name, REPORTS_DIR, limit=limit)
    except rpt.ReportNotFound as e:
        return err(404, str(e))
    except rpt.ReportError as e:
        return err(400, str(e))
    except Exception as e:          # 库文件缺失 / 表里没这一列等运行期问题
        return err(500, "报表执行失败", detail=f"{type(e).__name__}: {e}")
    return {"report": data}
