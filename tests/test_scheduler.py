"""调度（syncguard/scheduler.py）测试：cron 解析 + 到期执行。"""
import datetime as dt
import os
import shutil
import uuid

import pytest

from syncguard import engine, scheduler as sch
from syncguard.db import Db
from syncguard.simulator import generate

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "sched")


def test_cron_next_run():
    base = dt.datetime(2026, 12, 22, 10, 0, 0)          # 周二
    assert sch.next_run("*/15 * * * *", base) == "2026-12-22 10:15:00"
    assert sch.next_run("0 2 * * *", base) == "2026-12-23 02:00:00"
    assert sch.next_run("30 8 * * 1", base) == "2026-12-28 08:30:00"   # 下周一
    with pytest.raises(sch.CronError):
        sch.next_run("bogus", base)
    with pytest.raises(sch.CronError):
        sch.next_run("61 * * * *", base)


def test_schedule_crud(monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    try:
        r = sch.set_schedule("j1", "0 2 * * *")
        assert r["cron"] == "0 2 * * *" and r["enabled"] == 1 and r["next_run_at"]
        assert [x["name"] for x in sch.list_schedules()] == ["j1"]
        assert sch.set_enabled("j1", False)["enabled"] == 0
        assert sch.remove_schedule("j1") is True
        assert sch.list_schedules() == []
        with pytest.raises(sch.CronError):
            sch.set_schedule("j1", "bad cron")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_run_due_executes_job(make_job, monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    try:
        cfg = make_job(name="sched_job", rows=50, shard_size=25, page_size=25)
        engine.init_all(cfg, force=True)
        src = Db(cfg.source_dsn)
        generate(src, cfg.source_table, 50)
        src.close()

        jobs_dir = os.path.dirname(cfg.run_dir)
        shutil.copy(cfg.path, os.path.join(jobs_dir, "sched_job.yaml"))

        r = sch.set_schedule("sched_job", "* * * * *")
        nxt = dt.datetime.strptime(r["next_run_at"], "%Y-%m-%d %H:%M:%S") + dt.timedelta(minutes=1)
        ran = sch.run_due(jobs_dir, now=nxt)
        assert len(ran) == 1 and ran[0]["status"] == "ok" and ran[0]["batch_id"]
        assert sch.recent_runs(5)[0]["name"] == "sched_job"
        # 同一时刻再检查不会重复触发
        assert sch.run_due(jobs_dir, now=nxt) == []
    finally:
        shutil.rmtree(d, ignore_errors=True)
