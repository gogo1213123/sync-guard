r"""本地 JSON 文档存储：线程安全、原子写入、仅依赖标准库。

所有状态文件位于 SYNCGUARD_HOME（由 syncguard.connstore.home_dir() 决定）。
每个路径一把 threading.RLock；写入时先写同目录临时文件、flush + fsync，
再用 os.replace 原子替换目标文件，避免读到半截 JSON。
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import tempfile
import threading
import time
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


@contextlib.contextmanager
def _file_lock(path: str):
    """跨进程排他锁（v2.0.1）。

    以前只有 threading.RLock，同一进程多线程安全，但 Web 后台线程、调度线程、
    CLI 子进程同时写同一个 JSON 时就会丢更新；Windows 上还会因为另一个进程
    正打开目标文件而让 os.replace 报 PermissionError。
    用一个独立的 .lock 文件做排他（文件锁不影响目标文件的替换）。
    """
    lock_path = path + ".lock"
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    fh = open(lock_path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            while True:                      # LK_LOCK 只等待 10 秒，超时后重试
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.02)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()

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
    with _lock_for(path), _file_lock(path):
        return _read_unlocked(path, default)


def write_json(name: str, data: Any) -> None:
    """原子写入 JSON（UTF-8、ensure_ascii=False、LF）。"""
    path = path_for(name)
    with _lock_for(path), _file_lock(path):
        _write_unlocked(path, data)


def update_json(name: str, default: Any, fn: Callable[[Any], Any]) -> Any:
    """在锁内读-改-写 JSON。

    fn 收到当前文档（文件不存在时为 default 的深拷贝），可以原地修改并返回
    None，也可以返回替换后的新文档。fn 抛异常时不落盘。
    """
    path = path_for(name)
    with _lock_for(path), _file_lock(path):
        data = _read_unlocked(path, default)
        result = fn(data)
        if result is None:
            result = data
        _write_unlocked(path, result)
        return result