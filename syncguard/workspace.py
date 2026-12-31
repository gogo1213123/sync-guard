r"""v4.0.0 账号隔离：每个账号一个独立工作区。

v3.x 及以前所有账号共用 SYNCGUARD_HOME 根下的状态文件（jobs/、studio.json、scheduler.json、
tasks.json、std_tables.json、rule_tables/ ……），换个账号登录看到的还是同一份东西。
v4.0.0 起这些「账号自己的东西」全部放进各自的工作区：

    SYNCGUARD_HOME/
      users.json / session.key / connections.yaml   ← 全局：账号、会话签名、本机连接档案
      users/<username>/
        jobs/           作业 / 映射规格 YAML
        runs/           对账报告等运行产物（新建作业的默认 run_dir）
        studio.json     开发工作台布局
        scheduler.json  调度配置与运行记录
        tasks.json      异步任务队列
        task_logs/      异步任务日志
        std_tables.json 标准表目录（规则表导入的索引）
        rule_tables/    导入的规则表（统一后的 CSV）
        tmp/            docx 解析临时目录

升级兼容：v3.x 及以前的共享数据在 SYNCGUARD_HOME 根下，首次启动（run_web.py）时
``migrate_legacy()`` 会把它们整体挪进「admin」账号的工作区（只迁一次，记在
``users/.legacy_migrated.json``）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time

from syncguard.connstore import home_dir

# 和 webapp/api_users.py 的账号名校验一致；工作区目录名直接用账号名，所以这里必须挡住路径字符
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")

# v4.0.0：旧版放在 SYNCGUARD_HOME 根下、现在归到账号工作区的条目
LEGACY_ITEMS = ("jobs", "studio.json", "scheduler.json", "tasks.json", "task_logs",
                "std_tables.json", "rule_tables")
_MIGRATED_MARK = ".legacy_migrated.json"


class WorkspaceError(RuntimeError):
    pass


def check_username(username: str) -> str:
    """账号名 → 可安全当目录名的字符串（字母数字下划线点连字符，且不能是 . / ..）。"""
    name = str(username or "").strip()
    if not USERNAME_RE.match(name) or name in (".", ".."):
        raise WorkspaceError(f"账号名不能用作工作区目录：{username!r}")
    return name


def users_root(create: bool = True) -> str:
    path = os.path.join(home_dir(), "users")
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def user_root(username: str, create: bool = True) -> str:
    path = os.path.join(users_root(create=create), check_username(username))
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def user_path(username: str, *parts: str) -> str:
    """账号工作区下的路径（不自动建目录）。"""
    return os.path.join(user_root(username, create=False), *parts)


def state_key(username: str, name: str) -> str:
    """localstore 用的相对路径：users/<username>/<name>（相对 SYNCGUARD_HOME）。"""
    return f"users/{check_username(username)}/{name}"


def legacy_owner() -> str | None:
    """旧版共享数据归谁：优先 admin，其次最早创建的启用管理员 / 启用账号。"""
    from syncguard import auth
    try:
        users = auth.list_users()
    except Exception:
        return None
    if not users:
        return None
    active = [u for u in users if u.get("active")]
    if any(u["username"] == "admin" for u in active):
        return "admin"
    pool = [u for u in active if u.get("role") == "admin"] or active or users
    pool.sort(key=lambda u: (u.get("created_at") or "", u.get("username") or ""))
    return pool[0]["username"] if pool else None


def _move_into(src: str, dst: str) -> bool:
    """把 src 移到 dst；dst 已存在时合并（目录合并，同名文件保留 dst 原样）。返回有没有动过。"""
    if not os.path.exists(src):
        return False
    if not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        return True
    if os.path.isdir(src) and os.path.isdir(dst):
        moved = False
        for name in os.listdir(src):
            moved = _move_into(os.path.join(src, name), os.path.join(dst, name)) or moved
        try:
            os.rmdir(src)
        except OSError:
            pass
        return moved
    return False        # 目标已存在：不覆盖


def migrate_legacy(owner: str | None = None) -> dict:
    """把 v3.x 的 HOME 级共享数据搬进 owner 的工作区（幂等；整个 home 只迁一次）。

    返回 {"owner": ..., "moved": [...], "skipped": bool}。没有可迁的旧数据时 moved 为空。
    """
    home = home_dir()
    users_dir = os.path.join(home, "users")
    mark = os.path.join(users_dir, _MIGRATED_MARK)
    if os.path.exists(mark):
        return {"owner": "", "moved": [], "skipped": True}
    pending = [it for it in LEGACY_ITEMS if os.path.exists(os.path.join(home, it))]
    if not pending:
        return {"owner": "", "moved": [], "skipped": False}
    owner = owner or legacy_owner()
    if not owner:
        return {"owner": "", "moved": [], "skipped": True}   # 还没有账号：等有账号再迁
    dest = user_root(owner, create=True)
    moved = []
    for item in pending:
        if _move_into(os.path.join(home, item), os.path.join(dest, item)):
            moved.append(item)
    os.makedirs(users_dir, exist_ok=True)
    with open(mark, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"owner": owner, "moved": moved,
                   "at": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False, indent=2)
    return {"owner": owner, "moved": moved, "skipped": False}
