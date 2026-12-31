"""用户作业目录：默认放在仓库外的 ``SYNCGUARD_HOME`` 下。

仓库里的 ``examples/jobs`` 只作为示例；应用运行与每日使用只读取用户自己的作业目录，
避免把演示作业和真实作业混在一起。

v4.0.0 账号隔离：每个账号的作业放在 ``SYNCGUARD_HOME/users/<username>/jobs``
（``jobs_dir_for(username)``）；``user_jobs_dir()`` 是旧版的全局目录，保留给兼容场景。
"""
from __future__ import annotations

import os

from syncguard import workspace
from syncguard.connstore import home_dir


def user_jobs_dir(create: bool = True) -> str:
    """旧版全局作业目录：``SYNCGUARD_JOBS_DIR`` 或 ``SYNCGUARD_HOME/jobs``（不分账号）。"""
    path = os.environ.get("SYNCGUARD_JOBS_DIR") or os.path.join(home_dir(), "jobs")
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def jobs_dir_for(username: str, create: bool = True) -> str:
    """v4.0.0：某账号自己的作业目录 ``SYNCGUARD_HOME/users/<username>/jobs``。

    显式设了 ``SYNCGUARD_JOBS_DIR`` 时仍用它（单一目录覆盖，不再分账号 —— 测试 / 老脚本用）。
    """
    env = os.environ.get("SYNCGUARD_JOBS_DIR")
    if env:
        if create:
            os.makedirs(env, exist_ok=True)
        return env
    path = os.path.join(workspace.user_root(username, create=create), "jobs")
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def runs_dir_for(username: str, create: bool = True) -> str:
    """v4.0.0：该账号新建作业的默认 run_dir（对账报告等运行产物）。"""
    path = os.path.join(workspace.user_root(username, create=create), "runs")
    if create:
        os.makedirs(path, exist_ok=True)
    return path
