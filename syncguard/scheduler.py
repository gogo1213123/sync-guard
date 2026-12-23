"""获取层 · ETL 调度：按 cron 定时跑作业（架构图：获取层 → ETL 调度工具）。

调度配置存 SYNCGUARD_HOME/scheduler.db（仓库外，和账号 / 连接档案同目录）；
作业本身仍由 jobs/*.yaml 定义。

cron = 5 段：分 时 日 月 周（0/7 = 周日），支持 `*`、`*/n`、`a-b`、`a,b`。
后台循环在 run_web.py 启动时开一个 daemon 线程跑 loop()；设 SYNCGUARD_SCHEDULER=0 可关闭。
"""
from __future__ import annotations

import datetime as _dt
import os
import sqlite3
import time

import yaml

from syncguard.connstore import home_dir

DDL = [
    """CREATE TABLE IF NOT EXISTS sched_job (
        name          TEXT PRIMARY KEY,
        cron          TEXT NOT NULL,
        enabled       INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        next_run_at   TEXT,
        last_run_at   TEXT,
        last_status   TEXT,
        last_batch    TEXT,
        last_message  TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS sched_run (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        status      TEXT,
        batch_id    TEXT,
        message     TEXT
    )""",
]

RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
FMT = "%Y-%m-%d %H:%M:%S"


class CronError(RuntimeError):
    pass


def db_path() -> str:
    return os.path.join(home_dir(), "scheduler.db")


def _conn() -> sqlite3.Connection:
    os.makedirs(home_dir(), exist_ok=True)
    c = sqlite3.connect(db_path())
    c.row_factory = sqlite3.Row
    for d in DDL:
        c.execute(d)
    return c


def _now(now=None) -> str:
    return (now or _dt.datetime.now()).strftime(FMT)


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
def list_schedules() -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM sched_job ORDER BY name")]
    finally:
        c.close()


def get_schedule(name: str) -> dict | None:
    c = _conn()
    try:
        r = c.execute("SELECT * FROM sched_job WHERE name=?", (name,)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


def set_schedule(name: str, cron: str, enabled: bool = True) -> dict:
    cron = (cron or "").strip()
    nxt = next_run(cron)                      # 校验 + 算下次
    c = _conn()
    try:
        c.execute(
            "INSERT INTO sched_job(name, cron, enabled, created_at, next_run_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET cron=excluded.cron, enabled=excluded.enabled, "
            "next_run_at=excluded.next_run_at",
            (name, cron, 1 if enabled else 0, _now(), nxt))
        c.commit()
    finally:
        c.close()
    return get_schedule(name)


def remove_schedule(name: str) -> bool:
    c = _conn()
    try:
        cur = c.execute("DELETE FROM sched_job WHERE name=?", (name,))
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()


def set_enabled(name: str, enabled: bool) -> dict | None:
    c = _conn()
    try:
        c.execute("UPDATE sched_job SET enabled=? WHERE name=?", (1 if enabled else 0, name))
        c.commit()
    finally:
        c.close()
    return get_schedule(name)


def recent_runs(limit: int = 20) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(
            "SELECT * FROM sched_run ORDER BY id DESC LIMIT ?", (int(limit),))]
    finally:
        c.close()


def run_due(jobs_dir: str, now=None) -> list[dict]:
    """把到期的调度跑掉（单次检查）。返回本次跑了的 [{name, status, batch_id, message}]。"""
    from syncguard.config import load_job
    from syncguard import engine

    now = now or _dt.datetime.now()
    now_s = now.strftime(FMT)
    c = _conn()
    try:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM sched_job WHERE enabled=1 ORDER BY name")]
    finally:
        c.close()

    out = []
    for row in rows:
        if row["next_run_at"] and row["next_run_at"] > now_s:
            continue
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
        c = _conn()
        try:
            c.execute(
                "UPDATE sched_job SET next_run_at=?, last_run_at=?, last_status=?, "
                "last_batch=?, last_message=? WHERE name=?",
                (nxt, finished, status, batch, msg[:500], name))
            c.execute(
                "INSERT INTO sched_run(name, started_at, finished_at, status, batch_id, message) "
                "VALUES (?,?,?,?,?,?)",
                (name, started, finished, status, batch, msg[:500]))
            c.commit()
        finally:
            c.close()
        out.append({"name": name, "status": status, "batch_id": batch, "message": msg})
    return out


def loop(jobs_dir: str, interval: int = 30) -> None:
    """后台循环（run_web.py 启动时开 daemon 线程跑这个）。"""
    while True:
        try:
            run_due(jobs_dir)
        except Exception:
            pass
        time.sleep(interval)
