"""获取层 · ETL 调度：按 cron 定时跑作业（架构图：获取层 → ETL 调度工具）。

调度配置存账号工作区（v4.0.0：SYNCGUARD_HOME/users/<账号>/scheduler.json，账号之间互相独立；
不传 owner 时退回旧路径 SYNCGUARD_HOME/scheduler.json —— 兼容命令行 / 老测试）。
作业本身由该账号作业目录（SYNCGUARD_HOME/users/<账号>/jobs）的 *.yaml 定义。

cron = 5 段：分 时 日 月 周（0/7 = 周日），支持 `*`、`*/n`、`a-b`、`a,b`。
后台循环在 run_web.py 启动时开一个 daemon 线程跑 loop()（逐账号检查到期调度）；设 SYNCGUARD_SCHEDULER=0 可关闭。
"""
from __future__ import annotations

import datetime as _dt
import os
import threading
import time

import yaml

from syncguard import localstore
from syncguard import workspace

RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
FMT = "%Y-%m-%d %H:%M:%S"
_STATE_FILE = "scheduler.json"
_RUN_LOCK = threading.Lock()


class CronError(RuntimeError):
    pass


def _state_key(owner: str | None = None) -> str:
    """v4.0.0：调度状态按账号分文件（users/<账号>/scheduler.json）；owner 为空走旧路径。"""
    return workspace.state_key(owner, _STATE_FILE) if owner else _STATE_FILE


def state_path(owner: str | None = None) -> str:
    return localstore.path_for(_state_key(owner))


def _empty_state() -> dict:
    return {"next_run_id": 1, "jobs": {}, "runs": []}


def _state(doc=None, owner: str | None = None) -> dict:
    if doc is None:
        doc = localstore.read_json(_state_key(owner), _empty_state())
    if not isinstance(doc, dict):
        raise ValueError("调度数据文件格式错误：scheduler.json")
    jobs = doc.get("jobs")
    if jobs is None:
        jobs = {}
        doc["jobs"] = jobs
    if not isinstance(jobs, dict):
        raise ValueError("调度数据文件格式错误：jobs")
    runs = doc.get("runs")
    if runs is None:
        runs = []
        doc["runs"] = runs
    if not isinstance(runs, list):
        raise ValueError("调度数据文件格式错误：runs")
    if "next_run_id" not in doc:
        doc["next_run_id"] = 1
    return doc


def _now(now=None) -> str:
    return (now or _dt.datetime.now()).strftime(FMT)


def _job_view(name: str, raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"调度数据格式错误：{name}")
    return {
        "name": raw.get("name") or name,
        "cron": raw.get("cron") or "",
        "enabled": 1 if raw.get("enabled") else 0,
        "created_at": raw.get("created_at") or "",
        "next_run_at": raw.get("next_run_at"),
        "last_run_at": raw.get("last_run_at"),
        "last_status": raw.get("last_status"),
        "last_batch": raw.get("last_batch"),
        "last_message": raw.get("last_message"),
    }


def _run_view(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("调度运行记录格式错误")
    return {
        "id": int(raw.get("id") or 0),
        "name": raw.get("name") or "",
        "started_at": raw.get("started_at") or "",
        "finished_at": raw.get("finished_at"),
        "status": raw.get("status"),
        "batch_id": raw.get("batch_id"),
        "message": raw.get("message"),
    }


def _take_run_id(doc: dict, runs: list) -> int:
    try:
        next_id = int(doc.get("next_run_id") or 1)
    except (TypeError, ValueError):
        next_id = 1
    max_id = 0
    for raw in runs:
        if isinstance(raw, dict):
            try:
                max_id = max(max_id, int(raw.get("id") or 0))
            except (TypeError, ValueError):
                pass
    if next_id <= max_id:
        next_id = max_id + 1
    doc["next_run_id"] = next_id + 1
    return next_id


# ------------------------------------------------------------------ cron
def _field(tok: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in tok.split(","):
        part = part.strip()
        if not part:
            raise CronError(f"cron 字段为空：{tok!r}")
        step = 1
        if "/" in part:
            part, st = part.split("/", 1)
            try:
                step = int(st)
            except ValueError:
                raise CronError(f"cron 步长不是整数：{tok!r}") from None
            if step <= 0:
                raise CronError(f"cron 步长必须 > 0：{tok!r}")
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            try:
                a, b = (int(x) for x in part.split("-", 1))
            except ValueError:
                raise CronError(f"cron 区间不对：{tok!r}") from None
        else:
            try:
                a = b = int(part)
            except ValueError:
                raise CronError(f"cron 值不对：{tok!r}") from None
        if a < lo or b > hi or a > b:
            raise CronError(f"cron 值超出范围（{lo}-{hi}）：{part!r}")
        out.update(range(a, b + 1, step))
    return out


def parse_cron(expr: str):
    parts = (expr or "").split()
    if len(parts) != 5:
        raise CronError("cron 必须是 5 段：分 时 日 月 周（例：0 2 * * *）")
    fs = [_field(p, lo, hi) for p, (lo, hi) in zip(parts, RANGES)]
    fs[4] = {0 if x == 7 else x for x in fs[4]}
    return fs


def next_run(expr: str, after=None) -> str:
    """下一次匹配时间（严格晚于 after 的那一分钟）。"""
    fs = parse_cron(expr)
    base = (after or _dt.datetime.now()).replace(second=0, microsecond=0)
    d = base + _dt.timedelta(minutes=1)
    for _ in range(60 * 24 * 366):
        if (d.minute in fs[0] and d.hour in fs[1] and d.day in fs[2]
                and d.month in fs[3] and ((d.weekday() + 1) % 7) in fs[4]):
            return d.strftime(FMT)
        d += _dt.timedelta(minutes=1)
    raise CronError("一年内找不到匹配的时间")


# ------------------------------------------------------------------ 存取
def list_schedules(owner: str | None = None) -> list[dict]:
    state = _state(owner=owner)
    jobs = state["jobs"]
    return [_job_view(name, jobs[name]) for name in sorted(jobs)]


def get_schedule(name: str, owner: str | None = None) -> dict | None:
    state = _state(owner=owner)
    raw = state["jobs"].get(name)
    return _job_view(name, raw) if raw is not None else None


def set_schedule(name: str, cron: str, enabled: bool = True,
                 owner: str | None = None) -> dict:
    cron = (cron or "").strip()
    nxt = next_run(cron)                      # 校验 + 算下次
    created_at = _now()
    flag = 1 if enabled else 0

    def apply(doc: dict) -> dict:
        state = _state(doc)
        jobs = state["jobs"]
        raw = jobs.get(name)
        if raw is not None:
            view = _job_view(name, raw)
            view["cron"] = cron
            view["enabled"] = flag
            view["next_run_at"] = nxt
            jobs[name] = view
        else:
            jobs[name] = {
                "name": name,
                "cron": cron,
                "enabled": flag,
                "created_at": created_at,
                "next_run_at": nxt,
                "last_run_at": None,
                "last_status": None,
                "last_batch": None,
                "last_message": None,
            }
        return state

    localstore.update_json(_state_key(owner), _empty_state(), apply)
    return get_schedule(name, owner=owner)


def remove_schedule(name: str, owner: str | None = None) -> bool:
    removed = False

    def apply(doc: dict) -> dict:
        nonlocal removed
        state = _state(doc)
        if name in state["jobs"]:
            del state["jobs"][name]
            removed = True
        return state

    localstore.update_json(_state_key(owner), _empty_state(), apply)
    return removed


def set_enabled(name: str, enabled: bool, owner: str | None = None) -> dict | None:
    flag = 1 if enabled else 0

    def apply(doc: dict) -> dict:
        state = _state(doc)
        raw = state["jobs"].get(name)
        if raw is not None:
            view = _job_view(name, raw)
            view["enabled"] = flag
            state["jobs"][name] = view
        return state

    localstore.update_json(_state_key(owner), _empty_state(), apply)
    return get_schedule(name, owner=owner)


def recent_runs(limit: int = 20, owner: str | None = None) -> list[dict]:
    state = _state(owner=owner)
    n = int(limit)
    out = [_run_view(raw) for raw in reversed(state["runs"])]
    if n >= 0:
        out = out[:n]
    return out


def _record_run(doc: dict, *, name: str, started: str, finished: str,
                status: str, batch: str, message: str,
                next_run_at: str | None) -> dict:
    state = _state(doc)
    raw = state["jobs"].get(name)
    if raw is not None:
        view = _job_view(name, raw)
        view["next_run_at"] = next_run_at
        view["last_run_at"] = finished
        view["last_status"] = status
        view["last_batch"] = batch
        view["last_message"] = message[:500]
        state["jobs"][name] = view
    run_id = _take_run_id(state, state["runs"])
    state["runs"].append({
        "id": run_id,
        "name": name,
        "started_at": started,
        "finished_at": finished,
        "status": status,
        "batch_id": batch,
        "message": message[:500],
    })
    return state


def run_due(jobs_dir: str, now=None, owner: str | None = None) -> list[dict]:
    """把到期的调度跑掉（单次检查）。返回本次跑了的 [{name, status, batch_id, message}]。

    v4.0.0：owner = 账号 —— 读该账号的 scheduler.json，跑出来的批次也归该账号。
    """
    from syncguard.config import load_job
    from syncguard import engine

    with _RUN_LOCK:
        now = now or _dt.datetime.now()
        now_s = now.strftime(FMT)
        state = _state(owner=owner)
        due = []
        for name in sorted(state["jobs"]):
            raw = state["jobs"][name]
            view = _job_view(name, raw)
            if not view["enabled"]:
                continue
            if view["next_run_at"] and view["next_run_at"] > now_s:
                continue
            due.append(view)

        out = []
        for row in due:
            name = row["name"]
            started = _now(now)
            status, batch, msg = "ok", "", ""
            try:
                path = os.path.join(jobs_dir, f"{name}.yaml")
                with open(path, "r", encoding="utf-8") as f:
                    _raw = yaml.safe_load(f) or {}
                if str(_raw.get("kind") or "") == "aggregate":
                    from syncguard import aggregate as agg
                    r = agg.run(agg.load_aggregate_job(path))
                    msg = f"聚合 {r['rows']} 行 -> {r['table']}"
                elif str(_raw.get("kind") or "") == "join":
                    from syncguard import join as jn
                    r = jn.run(jn.load_join_job(path))
                    msg = f"融合 {r['rows']} 行 -> {r['table']}"
                else:
                    cfg = load_job(path)
                    cfg.owner = owner or ""        # v4.0.0：定时跑出来的批次归这个账号
                    stats = engine.run(cfg, log=lambda *a, **k: None)
                    batch = stats.get("batch_id") or ""
                    msg = f"读 {stats.get('read')} 写 {stats.get('written')}"
            except Exception as e:
                status = "failed"
                msg = f"{type(e).__name__}: {e}"
            finished = _now()

            try:
                nxt = next_run(row["cron"], now)
            except CronError:
                nxt = None

            localstore.update_json(
                _state_key(owner),
                _empty_state(),
                lambda doc, name=name, started=started, finished=finished,
                       status=status, batch=batch, msg=msg, nxt=nxt: _record_run(
                    doc,
                    name=name,
                    started=started,
                    finished=finished,
                    status=status,
                    batch=batch,
                    message=msg,
                    next_run_at=nxt,
                ),
            )
            out.append({"name": name, "status": status, "batch_id": batch, "message": msg})
        return out


def run_due_all(now=None) -> list[dict]:
    """v4.0.0：逐个启用账号检查到期调度（账号之间互相独立，各看各的 scheduler.json / jobs）。"""
    from syncguard import auth, jobstore

    out: list[dict] = []
    for user in auth.list_users():
        if not user.get("active"):
            continue
        name = user["username"]
        try:
            jobs_dir = jobstore.jobs_dir_for(name)
            out.extend(run_due(jobs_dir, now=now, owner=name))
        except Exception:
            continue
    return out


def loop(interval: int = 30) -> None:
    """后台循环（run_web.py 启动时开 daemon 线程跑这个）：每次把所有账号的到期调度都看一遍。"""
    while True:
        try:
            run_due_all()
        except Exception:
            pass
        time.sleep(interval)