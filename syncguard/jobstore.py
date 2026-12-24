"""用户作业目录：默认放在仓库外的 ``SYNCGUARD_HOME/jobs``。

仓库里的 ``examples/jobs`` 只作为示例；应用运行与每日使用只读取用户自己的作业目录，
避免把演示作业和真实作业混在一起。
"""
from __future__ import annotations

import os

from syncguard.connstore import home_dir


def user_jobs_dir(create: bool = True) -> str:
    """返回用户作业目录；``SYNCGUARD_JOBS_DIR`` 可覆盖，默认 ``SYNCGUARD_HOME/jobs``。"""
    path = os.environ.get("SYNCGUARD_JOBS_DIR") or os.path.join(home_dir(), "jobs")
    if create:
        os.makedirs(path, exist_ok=True)
    return path
