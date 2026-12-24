r"""本地 JSON 文档存储：线程安全、原子写入、仅依赖标准库。

所有状态文件位于 SYNCGUARD_HOME（由 syncguard.connstore.home_dir() 决定）。
每个路径一把 threading.RLock；写入时先写同目录临时文件、flush + fsync，
再用 os.replace 原子替换目标文件，避免读到半截 JSON。
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from typing import Any, Callable

from syncguard.connstore import home_dir

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def path_for(name: str) -> str:
    """返回 SYNCGUARD_HOME 下状态文件的绝对路径；禁止逃出该目录。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("状态文件名不能为空")
    home = os.path.abspath(home_dir())
    path = os.path.abspath(os.path.join(home, name))
    try:
        common = os.path.commonpath([home, path])
    except ValueError as exc:
        raise ValueError(f"状态文件必须位于 SYNCGUARD_HOME 内：{name!r}") from exc
    if os.path.normcase(common) != os.path.normcase(home):
        raise ValueError(f"状态文件必须位于 SYNCGUARD_HOME 内：{name!r}")
    return path


def _lock_for(path: str) -> threading.RLock:
    key = os.path.normcase(os.path.abspath(path))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _read_unlocked(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return copy.deepcopy(default)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_unlocked(path: str, data: Any) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=directory,
    )
    handle = None
    try:
        handle = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
        with handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        if handle is None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(name: str, default: Any = None) -> Any:
    """读取 JSON；文件不存在时返回 default 的深拷贝。"""
    path = path_for(name)
    with _lock_for(path):
        return _read_unlocked(path, default)


def write_json(name: str, data: Any) -> None:
    """原子写入 JSON（UTF-8、ensure_ascii=False、LF）。"""
    path = path_for(name)
    with _lock_for(path):
        _write_unlocked(path, data)


def update_json(name: str, default: Any, fn: Callable[[Any], Any]) -> Any:
    """在锁内读-改-写 JSON。

    fn 收到当前文档（文件不存在时为 default 的深拷贝），可以原地修改并返回
    None，也可以返回替换后的新文档。fn 抛异常时不落盘。
    """
    path = path_for(name)
    with _lock_for(path):
        data = _read_unlocked(path, default)
        result = fn(data)
        if result is None:
            result = data
        _write_unlocked(path, result)
        return result