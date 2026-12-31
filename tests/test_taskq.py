"""异步任务队列测试：syncguard/taskq.py（PostgreSQL + 单 worker）与 webapp/api_tasks.py。"""
import os
import shutil
import time
import uuid

import pytest
import yaml

from syncguard import auth, taskq
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "taskq")


@pytest.fixture()
def env(monkeypatch, pg_src_dsn, pg_dst_dsn):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    home = os.path.join(d, "home")
    jobs = os.path.join(d, "jobs")
    os.makedirs(home, exist_ok=True)
    os.makedirs(jobs, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", home)
    yield {
        "root": d,
        "home": home,
        "jobs": jobs,
        "src_dsn": pg_src_dsn,
        "dst_dsn": pg_dst_dsn,
    }
    assert taskq.wait_idle(10.0), "测试结束时仍有任务 / worker 线程没结束"
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def client(env, monkeypatch):
    pytest.importorskip("fastapi.testclient")
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from webapp import api_tasks, api_v1
    from webapp.api_tasks import router as api_tasks_router
    from webapp.api_v1 import router as api_v1_router

    monkeypatch.setattr(api_tasks, "JOBS_DIR", env["jobs"])
    monkeypatch.setattr(api_v1, "JOBS_DIR", env["jobs"])
    app = FastAPI()
    app.include_router(api_v1_router)
    app.include_router(api_tasks_router)
    return TestClient(app, follow_redirects=False)


def _make_aggregate_job(env: dict, name: str) -> str:
    """在 PG 测试 schema 建源表 + 聚合作业 yaml，返回目标 DSN。"""
    src = Db(env["src_dsn"])
    try:
        src.execute("CREATE TABLE t_detail (id INTEGER, dept TEXT, amount DOUBLE PRECISION)")
        src.bulk_write("INSERT INTO t_detail (id, dept, amount)", "", 3,
                       [(1, "D1", 10.0), (2, "D1", 20.0), (3, "D2", 5.0)])
    finally:
        src.close()

    spec = {
        "name": name,
        "kind": "aggregate",
        "layer": "企业模型",
        "source": {"dsn": env["src_dsn"], "table": "t_detail"},
        "target": {"dsn": env["dst_dsn"], "table": "dm_t"},
        "group_by": ["dept"],
        "metrics": [{"name": "cnt", "fn": "count", "column": "*", "dtype": "integer"}],
    }
    with open(os.path.join(env["jobs"], f"{name}.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return env["dst_dsn"]


def _wait_done(task_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = taskq.get_task(task_id)
        if last and last["status"] in ("done", "failed"):
            return last
        time.sleep(0.05)
    raise AssertionError(f"任务在 {timeout}s 内未结束：{last}")


def _wait_done_api(client, task_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get(f"/api/v1/tasks/{task_id}")
        assert r.status_code == 200, r.text
        last = r.json()["task"]
        if last["status"] in ("done", "failed"):
            return last
        time.sleep(0.05)
    raise AssertionError(f"任务在 {timeout}s 内未结束：{last}")


def _user(name="op_task", pwd="secret123", role="operator"):
    try:
        auth.create_user(name, pwd, role)
    except auth.AuthError:
        pass


def _login(c, name="op_task", pwd="secret123", role="operator"):
    _user(name, pwd, role)
    r = c.post("/api/v1/auth/login", json={"username": name, "password": pwd})
    assert r.status_code == 200, r.text
    return r


def _csrf(c):
    return c.cookies.get("sg_csrf")


# ------------------------------------------------------------------ taskq
def test_submit_aggregate_job_done(env):
    tgt_dsn = _make_aggregate_job(env, "agg_task")

    tid = taskq.submit("agg_task", env["jobs"])
    assert tid.startswith("T") and len(tid) > 12

    t = _wait_done(tid)
    assert t["status"] == "done", t
    assert t["job"] == "agg_task"
    assert t["created_at"] and t["started_at"] and t["finished_at"]
    assert "聚合作业" in t["log"] and "[done]" in t["log"]

    db = Db(tgt_dsn)
    try:
        assert db.scalar("SELECT COUNT(*) FROM dm_t") == 2
    finally:
        db.close()

    items = taskq.list_tasks(20)
    assert items and items[0]["id"] == tid and items[0]["status"] == "done"
    assert "log" not in items[0]              # 列表不返回大字段 log

    # 同一秒内再提交一个：按提交顺序倒序排在最前
    tid2 = taskq.submit("agg_task", env["jobs"])
    _wait_done(tid2)
    assert taskq.list_tasks(1)[0]["id"] == tid2
    assert len(taskq.list_tasks(20)) == 2
    assert taskq.get_task("T_not_exist") is None


def test_submit_missing_job_failed(env):
    tid = taskq.submit("no_such_job", env["jobs"])
    t = _wait_done(tid)
    assert t["status"] == "failed"
    assert t["message"] and "no_such_job" in t["message"]
    assert t["finished_at"]
    assert "[failed]" in t["log"]


def test_submit_sync_job_writes_log(env, make_job):
    """普通同步作业：engine.run 的 log 回调逐行写进 task.log。"""
    from syncguard import engine
    from syncguard.simulator import generate

    cfg = make_job(name="sync_task", rows=50, shard_size=25, page_size=25)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, 50)
    finally:
        src.close()
    jobs_dir = os.path.dirname(cfg.run_dir)
    shutil.copy(cfg.path, os.path.join(jobs_dir, "sync_task.yaml"))

    tid = taskq.submit("sync_task", jobs_dir)
    t = _wait_done(tid)
    assert t["status"] == "done", t
    assert "[batch]" in t["log"] and "[done]" in t["log"]
    assert "写 50" in t["message"]

    db = Db(cfg.target_dsn)
    try:
        assert db.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}") == 50
    finally:
        db.close()
    assert taskq.wait_idle(10.0)   # 不在 make_job 清理前留下 worker


# ------------------------------------------------------------------ API
def test_run_async_api(client, env):
    tgt_dsn = _make_aggregate_job(env, "agg_async")
    _login(client, "op_async", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    r = client.post("/api/v1/jobs/agg_async/run-async", headers=h)
    assert r.status_code == 202, r.text
    task_id = r.json()["task_id"]
    assert task_id.startswith("T")

    done = _wait_done_api(client, task_id)
    assert done["status"] == "done", done
    assert "聚合作业" in done["log"]

    r = client.get(f"/api/v1/tasks/{task_id}")
    assert r.status_code == 200, r.text
    t = r.json()["task"]
    assert t["id"] == task_id and t["status"] == "done" and t["log"]

    r = client.get("/api/v1/tasks?limit=20")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert any(it["id"] == task_id for it in items)
    assert all("log" not in it for it in items)

    db = Db(tgt_dsn)
    try:
        assert db.scalar("SELECT COUNT(*) FROM dm_t") == 2
    finally:
        db.close()

    # 不存在的任务 / 作业
    assert client.get("/api/v1/tasks/T_nope").status_code == 404
    assert client.post("/api/v1/jobs/no_such_job/run-async", headers=h).status_code == 404

    # 映射规格不能进异步队列
    with open(os.path.join(env["jobs"], "map_async.yaml"), "w",
              encoding="utf-8", newline="\n") as f:
        yaml.safe_dump({"name": "map_async", "fields": [{"from": "a", "to": "b"}]},
                       f, allow_unicode=True)
    assert client.post("/api/v1/jobs/map_async/run-async", headers=h).status_code == 422

    # viewer：GET /tasks 200，但不能提交异步任务
    _login(client, "vw_async", "secret123", "viewer")
    assert client.get("/api/v1/tasks").status_code == 200
    r = client.post("/api/v1/jobs/agg_async/run-async", headers={"X-CSRF-Token": _csrf(client)})
    assert r.status_code == 403

    # operator 但没有 CSRF → 403
    _login(client, "op_async2", "secret123", "operator")
    r = client.post("/api/v1/jobs/agg_async/run-async")
    assert r.status_code == 403 and "CSRF" in r.json()["error"]

    # 未登录 → 401
    client.cookies.clear()
    assert client.get("/api/v1/tasks").status_code == 401


def test_run_async_queue_full_returns_429(client, env, monkeypatch):
    """队列满：taskq.TaskQueueFull → 429，并留一条 rejected 任务（v2.0.1 补漏）。"""
    import queue as _queue

    from syncguard import localstore

    _make_aggregate_job(env, "agg_full")
    _login(client, "op_full", "secret123", "operator")
    h = {"X-CSRF-Token": _csrf(client)}

    q = _queue.Queue(maxsize=1)
    q.put(("busy", "agg_full", env["jobs"], None))     # 先占满（v4.0.0：队列项多了 owner 一列）
    monkeypatch.setattr(taskq, "_Q", q)

    r = client.post("/api/v1/jobs/agg_full/run-async", headers=h)
    assert r.status_code == 429, r.text
    assert "队列已满" in r.json()["error"]
    # v4.0.0：任务按账号隔离，op_full 的 tasks.json 在 users/op_full/ 下
    state = localstore.read_json("users/op_full/tasks.json", {"tasks": {}})
    assert any(t.get("status") == "rejected" for t in state["tasks"].values())
    # 清掉占位任务：env fixture 的 wait_idle 会看 unfinished_tasks
    q.get_nowait()
    q.task_done()
