"""v1.7.0 异步任务队列：把作业放到后台按顺序执行，实时把日志写进 SQLite。

设计：
- 存储放 SYNCGUARD_HOME/task.db（仓库外，和账号 / 调度 / 连接档案同目录）；
  表 task 一行一个任务：queued → running → done / failed。
- 一个 daemon worker 线程 + 内存队列，同时只跑 1 个作业；首次 submit 时才懒启动线程，
  import 本模块不会起线程；队列清空后 worker 自行退出，下次 submit 再拉起。
- sqlite 连接不跨线程：每个操作 / worker 线程各自新开连接；WAL 让读列表不被写日志阻塞。
- 执行口径与 webapp/api_v1.py 的 job_run 保持一致：
    aggregate → syncguard.aggregate.run(load_aggregate_job(path))
    join      → syncguard.join.run(load_join_job(path))
    其他      → config.load_job(path) + engine.run(cfg, log=...)
"""
from __future__ import annotations

import datetime as _dt
import os
import queue
import sqlite3
import threading
import time
import uuid

from syncguard.connstore import home_dir

FMT = "%Y-%m-%d %H:%M:%S"

DDL = """CREATE TABLE IF NOT EXISTS task (
    id          TEXT PRIMARY KEY,
    job         TEXT NOT NULL,
    status      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    started_at  TEXT,
    finished_at TEXT,
    message     TEXT,
    log         TEXT NOT NULL DEFAULT ''
)"""

_Q: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
_LOCK = threading.Lock()
_WORKER: threading.Thread | None = None


def db_path() -> str:
    return os.path.join(home_dir(), "task.db")


def _now() -> str:
    return _dt.datetime.now().strftime(FMT)


def _new_id() -> str:
    return "T" + _dt.datetime.now().strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:6]


def _connect() -> sqlite3.Connection:
    """每个线程 / 每次操作新开连接（sqlite 连接不能跨线程共享）。"""
    d = home_dir()
    os.makedirs(d, exist_ok=True)
    c = sqlite3.connect(db_path(), timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout = 15000")
    return c


def _init_db() -> None:
    """建表 + 打开 WAL（只在 submit 持锁时调用，避免并发建表竞争）。"""
    c = _connect()
    try:
        c.execute("PRAGMA journal_mode = WAL")
        c.execute(DDL)
        c.commit()
    finally:
        c.close()


# ------------------------------------------------------------------ 公开 API
def submit(job_name: str, jobs_dir: str) -> str:
    """提交一个异步任务，返回 task_id（T + 时间戳 + 随机）。"""
    job_name = (job_name or "").strip()
    task_id = _new_id()
    created = _now()
    with _LOCK:
        _init_db()
        c = _connect()
        try:
            c.execute(
                "INSERT INTO task(id, job, status, created_at, message, log) VALUES (?,?,?,?,?,?)",
                (task_id, job_name, "queued", created, "", ""))
            c.commit()
        finally:
            c.close()
        _Q.put((task_id, job_name, jobs_dir))
        _ensure_worker_locked()
    return task_id


def list_tasks(limit: int = 20) -> list[dict]:
    """最近的任务（新的在前）；不含 log 大字段（要日志用 get_task）。"""
    try:
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        limit = 20
    c = _connect()
    try:
        try:
            rows = c.execute(
                "SELECT id, job, status, created_at, started_at, finished_at, message "
                "FROM task ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e).lower():
                return []
            raise
        return [dict(r) for r in rows]
    finally:
        c.close()


def get_task(task_id: str) -> dict | None:
    """任务详情（含 log）；不存在返回 None。"""
    if not task_id:
        return None
    c = _connect()
    try:
        try:
            row = c.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e).lower():
                return None
            raise
        return dict(row) if row else None
    finally:
        c.close()


def wait_idle(timeout: float = 5.0) -> bool:
    """等已提交任务全部跑完、worker 线程退出（测试 / 进程退出前用）。"""
    deadline = time.time() + max(0.0, float(timeout))
    while True:
        t = _WORKER
        if t is None:
            return _Q.unfinished_tasks == 0
        remain = max(0.0, deadline - time.time())
        t.join(timeout=remain)
        if not t.is_alive():
            return True
        if time.time() >= deadline:
            return False


# ------------------------------------------------------------------ worker
def _ensure_worker_locked() -> None:
    """调用方必须持有 _LOCK。保证同时最多 1 个 worker 线程。"""
    global _WORKER
    if _WORKER is not None and _WORKER.is_alive():
        return
    t = threading.Thread(target=_worker_loop, name="syncguard-taskq", daemon=True)
    _WORKER = t
    t.start()


def _worker_loop() -> None:
    global _WORKER
    while True:
        try:
            task_id, job_name, jobs_dir = _Q.get_nowait()
        except queue.Empty:
            with _LOCK:
                if _Q.empty():
                    if _WORKER is threading.current_thread():
                        _WORKER = None
                    return
                continue
        try:
            _run_task(task_id, job_name, jobs_dir)
        except Exception:
            pass        # _run_task 已尽力把失败写回 DB；worker 不能因为单条任务挂掉
        finally:
            _Q.task_done()


def _resolve_job(job_name: str, jobs_dir: str) -> str:
    name = (job_name or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"非法作业名：{job_name!r}")
    path = os.path.join(jobs_dir, f"{name}.yaml")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"找不到作业配置：{name}.yaml")
    return path


def _run_job(job_name: str, jobs_dir: str, log) -> str:
    """按 job 的 kind 执行一次，返回一句话结果（写进 task.message）。"""
    import yaml

    from syncguard import engine
    from syncguard.config import load_job

    path = _resolve_job(job_name, jobs_dir)
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    kind = str(raw.get("kind") or "")
    if kind == "indicator":
        raise ValueError("这是指标作业，请到「指标开发」页操作")
    if "fields" in raw:
        raise ValueError("这是映射规格，不能进入异步作业队列")
    if kind == "aggregate":
        from syncguard import aggregate as agg
        log(f"[task] 聚合作业 {job_name} 开始")
        r = agg.run(agg.load_aggregate_job(path))
        log(f"[done] 聚合完成：{r['rows']} 行 -> {r['table']}")
        return f"聚合 {r['rows']} 行 -> {r['table']}"
    if kind == "join":
        from syncguard import join as jn
        log(f"[task] 融合作业 {job_name} 开始")
        r = jn.run(jn.load_join_job(path))
        log(f"[done] 融合完成：{r['rows']} 行 -> {r['table']}")
        return f"融合 {r['rows']} 行 -> {r['table']}"
    cfg = load_job(path)
    log(f"[task] 同步作业 {job_name} 开始")
    stats = engine.run(cfg, log=log)
    return (f"批次 {stats.get('batch_id') or '-'}：读 {stats.get('read', 0)} "
            f"写 {stats.get('written', 0)}")


def _run_task(task_id: str, job_name: str, jobs_dir: str) -> None:
    c = _connect()
    try:
        c.execute("UPDATE task SET status='running', started_at=?, message='' WHERE id=?",
                  (_now(), task_id))
        c.commit()

        def log(*args, **kwargs) -> None:
            line = " ".join(str(a) for a in args if a is not None).rstrip("\n")
            if not line:
                return
            c.execute("UPDATE task SET log = COALESCE(log, '') || ? WHERE id=?",
                      (line + "\n", task_id))
            c.commit()

        try:
            message = _run_job(job_name, jobs_dir, log)
            status = "done"
        except Exception as e:
            status = "failed"
            message = f"{type(e).__name__}: {e}"
            try:
                log(f"[failed] {message}")
            except Exception:
                pass
        c.execute("UPDATE task SET status=?, finished_at=?, message=? WHERE id=?",
                  (status, _now(), message[:1000], task_id))
        c.commit()
    except Exception as e:
        try:
            c.execute("UPDATE task SET status='failed', finished_at=?, message=? WHERE id=?",
                      (_now(), f"{type(e).__name__}: {e}"[:1000], task_id))
            c.commit()
        except Exception:
            pass
    finally:
        c.close()