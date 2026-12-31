"""v1.7.0 异步任务队列：把作业放到后台按顺序执行，实时把日志写到独立日志文件。

设计：
- 元数据按账号存（v4.0.0：SYNCGUARD_HOME/users/<账号>/tasks.json，日志在 users/<账号>/task_logs/<id>.log；
  不传 owner 时退回旧路径 SYNCGUARD_HOME/tasks.json —— 兼容命令行 / 老测试）；
  任务状态 queued → running → done / failed。
- 一个 daemon worker 线程 + 内存队列，同时只跑 1 个作业；首次 submit 时才懒启动线程，
  import 本模块不会起线程；队列清空后 worker 自行退出，下次 submit 再拉起。
- 元数据用 localstore 的原子 JSON 写入；日志逐行追加并 flush，轮询可实时看到。
- 执行口径与 webapp/api_v1.py 的 job_run 保持一致：
    aggregate → syncguard.aggregate.run(load_aggregate_job(path))
    join      → syncguard.join.run(load_join_job(path))
    其他      → config.load_job(path) + engine.run(cfg, log=...)
"""
from __future__ import annotations

import datetime as _dt
import os
import queue
import threading
import time
import uuid

from syncguard import localstore
from syncguard import workspace

FMT = "%Y-%m-%d %H:%M:%S"
_TASKS_FILE = "tasks.json"
_LOG_DIR = "task_logs"

# v2.0.1：以前 queue 无上限，operator 连点「运行」就能把内存与 tasks.json 撞满。
# 满了返回 429，让用户等前面的任务跑完。
QUEUE_MAX = 200
_Q: "queue.Queue[tuple[str, str, str, str | None]]" = queue.Queue(maxsize=QUEUE_MAX)

class TaskQueueFull(RuntimeError):
    """队列已满（v2.0.1）；API 层转成 429。"""
_LOCK = threading.Lock()
_WORKER: threading.Thread | None = None


def _state_key(owner: str | None = None) -> str:
    """v4.0.0：任务元数据按账号分文件（users/<账号>/tasks.json）；owner 为空走旧路径。"""
    return workspace.state_key(owner, _TASKS_FILE) if owner else _TASKS_FILE


def state_path(owner: str | None = None) -> str:
    return localstore.path_for(_state_key(owner))


def _now() -> str:
    return _dt.datetime.now().strftime(FMT)


def _new_id() -> str:
    return "T" + _dt.datetime.now().strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:6]


def _empty_state() -> dict:
    return {"tasks": {}}


def _tasks_map(doc: dict) -> dict:
    if not isinstance(doc, dict):
        raise ValueError("任务数据文件格式错误：tasks.json")
    tasks = doc.get("tasks")
    if tasks is None:
        tasks = {}
        doc["tasks"] = tasks
    if not isinstance(tasks, dict):
        raise ValueError("任务数据文件格式错误：tasks")
    return tasks


def _task_view(raw: object, log: str | None = None) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("任务记录格式错误")
    out = {
        "id": raw.get("id") or "",
        "job": raw.get("job") or "",
        "status": raw.get("status") or "",
        "created_at": raw.get("created_at") or "",
        "started_at": raw.get("started_at"),
        "finished_at": raw.get("finished_at"),
        "message": raw.get("message") or "",
    }
    if log is not None:
        out["log"] = log
    return out


def _log_path(task_id: str, owner: str | None = None) -> str:
    name = os.path.join(_LOG_DIR, f"{task_id}.log")
    return localstore.path_for(workspace.state_key(owner, name) if owner else name)


def _touch_log(task_id: str, owner: str | None = None) -> None:
    path = _log_path(task_id, owner)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n"):
        pass


def _append_log(task_id: str, text: str, owner: str | None = None) -> None:
    path = _log_path(task_id, owner)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()


def _read_log(task_id: str, owner: str | None = None) -> str:
    path = _log_path(task_id, owner)
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _update_task(task_id: str, owner: str | None = None, **fields) -> None:
    def apply(doc: dict) -> dict:
        tasks = _tasks_map(doc)
        raw = tasks.get(task_id)
        if isinstance(raw, dict):
            raw.update(fields)
            tasks[task_id] = raw
        return doc

    localstore.update_json(_state_key(owner), _empty_state(), apply)


# ------------------------------------------------------------------ 公开 API
def submit(job_name: str, jobs_dir: str, owner: str | None = None) -> str:
    """提交一个异步任务，返回 task_id（T + 时间戳 + 随机）。v4.0.0：owner = 账号。"""
    job_name = (job_name or "").strip()
    task_id = _new_id()
    created = _now()
    with _LOCK:
        def insert(doc: dict) -> dict:
            tasks = _tasks_map(doc)
            tasks[task_id] = {
                "id": task_id,
                "job": job_name,
                "status": "queued",
                "created_at": created,
                "started_at": None,
                "finished_at": None,
                "message": "",
            }
            return doc

        localstore.update_json(_state_key(owner), _empty_state(), insert)
        try:
            _Q.put_nowait((task_id, job_name, jobs_dir, owner))
        except queue.Full:
            # 没进队列就把状态改成 rejected，不留下一个永远 queued 的僵尸任务
            _update_task(task_id, owner=owner, status="rejected",
                         message=f"任务队列已满（上限 {QUEUE_MAX}），本次未执行")
            raise TaskQueueFull(
                f"任务队列已满（上限 {QUEUE_MAX}），等前面的任务跑完再提交"
            ) from None
        _ensure_worker_locked()
    return task_id


def list_tasks(limit: int = 20, owner: str | None = None) -> list[dict]:
    """最近的任务（新的在前，只看该账号的）；不含 log 大字段（要日志用 get_task）。"""
    try:
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        limit = 20
    doc = localstore.read_json(_state_key(owner), _empty_state())
    tasks = _tasks_map(doc)
    items = [(idx, _task_view(raw)) for idx, raw in enumerate(tasks.values())]
    items.sort(key=lambda pair: (pair[1]["created_at"], pair[0]), reverse=True)
    return [item for _, item in items[:limit]]


def get_task(task_id: str, owner: str | None = None) -> dict | None:
    """任务详情（含 log，只看该账号的）；不存在返回 None。"""
    if not task_id:
        return None
    doc = localstore.read_json(_state_key(owner), _empty_state())
    raw = _tasks_map(doc).get(task_id)
    if not isinstance(raw, dict):
        return None
    return _task_view(raw, log=_read_log(task_id, owner))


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
            task_id, job_name, jobs_dir, owner = _Q.get_nowait()
        except queue.Empty:
            with _LOCK:
                if _Q.empty():
                    if _WORKER is threading.current_thread():
                        _WORKER = None
                    return
                continue
        try:
            _run_task(task_id, job_name, jobs_dir, owner)
        except Exception:
            pass        # _run_task 已尽力把失败写回元数据；worker 不能因为单条任务挂掉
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


def _run_task(task_id: str, job_name: str, jobs_dir: str, owner: str | None = None) -> None:
    try:
        _touch_log(task_id, owner)
        _update_task(task_id, owner=owner, status="running", started_at=_now(), message="")

        def log(*args, **kwargs) -> None:
            line = " ".join(str(a) for a in args if a is not None).rstrip("\n")
            if not line:
                return
            _append_log(task_id, line + "\n", owner)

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
        _update_task(task_id, owner=owner, status=status, finished_at=_now(), message=message[:1000])
    except Exception as e:
        try:
            _update_task(
                task_id,
                owner=owner,
                status="failed",
                finished_at=_now(),
                message=f"{type(e).__name__}: {e}"[:1000],
            )
        except Exception:
            pass