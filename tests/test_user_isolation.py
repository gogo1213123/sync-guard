# -*- coding: utf-8 -*-
"""v4.0.0 账号隔离测试：每个账号一个工作区 —— 作业 / 工作台 / 调度 / 任务 / 规则表 / 批次都互相独立。"""
import os
import shutil
import uuid

import pytest

from syncguard import auth, jobstore, taskq, workspace

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "isolation")


@pytest.fixture()
def home(monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    monkeypatch.delenv("SYNCGUARD_JOBS_DIR", raising=False)
    monkeypatch.delenv("SYNCGUARD_JOB", raising=False)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def client(home):
    pytest.importorskip("fastapi.testclient")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from webapp import api_v1
    from webapp.app import app

    api_v1._DB_SESSIONS.clear()
    yield TestClient(app, follow_redirects=False)
    api_v1._DB_SESSIONS.clear()


def _login_client(c, name, role="operator"):
    try:
        auth.create_user(name, "secret123", role)
    except auth.AuthError:
        pass
    c.cookies.clear()
    r = c.post("/api/v1/auth/login", json={"username": name, "password": "secret123"})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": c.cookies.get("sg_csrf")}


# ---------------- 工作区目录 + 旧数据迁移 ----------------
def test_legacy_home_migrates_into_admin_workspace(home):
    """v3.x 的 HOME 根下共享数据 → 第一次启动整体搬进 admin 工作区；只迁一次。"""
    os.makedirs(os.path.join(home, "jobs"))
    with open(os.path.join(home, "jobs", "old.yaml"), "w", encoding="utf-8") as f:
        f.write("name: old\n")
    for fn in ("studio.json", "scheduler.json", "tasks.json", "std_tables.json"):
        with open(os.path.join(home, fn), "w", encoding="utf-8") as f:
            f.write("{}")
    os.makedirs(os.path.join(home, "rule_tables"))
    with open(os.path.join(home, "rule_tables", "r.csv"), "w", encoding="utf-8") as f:
        f.write("a\n")
    os.makedirs(os.path.join(home, "task_logs"))
    with open(os.path.join(home, "task_logs", "T1.log"), "w", encoding="utf-8") as f:
        f.write("log\n")

    auth.create_user("admin", "secret123", "admin")
    res = workspace.migrate_legacy()
    assert res["owner"] == "admin"
    assert set(res["moved"]) == {"jobs", "studio.json", "scheduler.json", "tasks.json",
                                 "task_logs", "std_tables.json", "rule_tables"}

    dst = os.path.join(home, "users", "admin")
    assert os.path.isfile(os.path.join(dst, "jobs", "old.yaml"))
    assert os.path.isfile(os.path.join(dst, "rule_tables", "r.csv"))
    assert not os.path.exists(os.path.join(home, "jobs"))
    assert workspace.state_key("admin", "studio.json") == "users/admin/studio.json"
    assert workspace.user_path("admin", "jobs") == os.path.join(dst, "jobs")

    # 幂等：第二次调用直接跳过
    assert workspace.migrate_legacy()["skipped"] is True

    # 账号名不能带路径
    with pytest.raises(workspace.WorkspaceError):
        workspace.user_root("../evil")
    with pytest.raises(auth.AuthError):
        auth.create_user("../evil", "secret123", "viewer")


# ---------------- 工作台 / 标准表：按账号隔离 ----------------
def test_studio_and_std_tables_isolated_between_accounts(client):
    h_alice = _login_client(client, "alice")
    r = client.put("/api/v1/studio", headers=h_alice, json={"flows": {"wf:a": "阿丽的工作流"}})
    assert r.status_code == 200, r.text

    csv_text = "表名,字段名,数据项,类型,长度,必填,主键\nods_alice,id,编号,字符型,10,是,Y\n"
    r = client.post("/api/v1/std-tables/import",
                    files={"file": ("alice.csv", csv_text.encode("utf-8"), "text/csv")},
                    headers=h_alice)
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/std-tables").json()["items"][0]["table"] == "ods_alice"

    # 换 bob 登录：工作台布局、标准表 / 规则表都不该看到 alice 的
    h_bob = _login_client(client, "bob")
    assert client.get("/api/v1/studio").json() == {"flows": {}, "positions": {}, "customFlows": []}
    body = client.get("/api/v1/std-tables").json()
    assert body["items"] == [] and body["files"] == []
    assert body["dir"].replace("\\", "/").endswith("users/bob/rule_tables")
    assert client.get("/api/v1/std-tables/ods_alice").status_code == 404

    # bob 自己存一份，不覆盖 alice 的
    client.put("/api/v1/studio", headers=h_bob, json={"flows": {"wf:a": "鲍勃的工作流"}})
    _login_client(client, "alice")
    assert client.get("/api/v1/studio").json()["flows"] == {"wf:a": "阿丽的工作流"}


# ---------------- 作业 / 调度 / 运行记录：按账号隔离（同名作业也不串） ----------------
def test_jobs_schedules_and_runs_isolated_between_accounts(client, make_job):
    from syncguard import engine
    from syncguard.db import Db
    from syncguard.simulator import generate

    cfg = make_job(name="iso_sync", rows=40, shard_size=20, page_size=20)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, 40)
    finally:
        src.close()

    # 同名同配置的作业分别放进两个账号的工作区（目标库是同一个）
    for u in ("alice", "bob"):
        shutil.copy(cfg.path, os.path.join(jobstore.jobs_dir_for(u), "iso_sync.yaml"))

    h_alice = _login_client(client, "alice")
    r = client.get("/api/v1/jobs")
    assert [j["id"] for j in r.json()["items"]] == ["iso_sync"]

    # alice 设调度 + 跑一批
    r = client.post("/api/v1/schedules/iso_sync", headers=h_alice, json={"cron": "0 2 * * *"})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/jobs/iso_sync/run", headers=h_alice)
    assert r.status_code == 200, r.text
    bid_alice = r.json()["stats"]["batch_id"]
    assert bid_alice and r.json()["operator"] == "alice"
    assert [it["batch_id"] for it in client.get("/api/v1/runs?job=iso_sync").json()["items"]] == [bid_alice]

    # bob：同名作业 / 同名调度 / 批次都各是各的
    h_bob = _login_client(client, "bob")
    sched_bob = client.get("/api/v1/schedules").json()
    job_bob = [j for j in sched_bob["jobs"] if j["name"] == "iso_sync"]
    assert job_bob and job_bob[0]["schedule"] is None and sched_bob["runs"] == []
    assert client.get("/api/v1/runs?job=iso_sync").json()["items"] == []
    assert client.get(f"/api/v1/runs/{bid_alice}?job=iso_sync").status_code == 404
    assert client.post(f"/api/v1/runs/{bid_alice}/reconcile?job=iso_sync",
                       headers=h_bob).status_code == 404

    # bob 自己也跑一批：同名作业不撞锁，批次归 bob
    r = client.post("/api/v1/jobs/iso_sync/run", headers=h_bob)
    assert r.status_code == 200, r.text
    bid_bob = r.json()["stats"]["batch_id"]
    assert bid_bob and bid_bob != bid_alice
    assert [it["batch_id"] for it in client.get("/api/v1/runs?job=iso_sync").json()["items"]] == [bid_bob]
    assert client.post(f"/api/v1/runs/{bid_bob}/reconcile?job=iso_sync",
                       headers=h_bob).status_code == 200

    # 回到 alice：还是只有她自己那一批
    _login_client(client, "alice")
    assert [it["batch_id"] for it in client.get("/api/v1/runs?job=iso_sync").json()["items"]] == [bid_alice]
    assert client.get(f"/api/v1/runs/{bid_bob}?job=iso_sync").status_code == 404


# ---------------- 异步任务队列：按账号隔离 ----------------
def test_task_queue_isolated_between_accounts(home):
    t_alice = taskq.submit("no_such_job", jobstore.jobs_dir_for("alice"), owner="alice")
    t_bob = taskq.submit("no_such_job", jobstore.jobs_dir_for("bob"), owner="bob")
    assert taskq.wait_idle(20.0), "任务队列没在超时内跑完"

    assert [t["id"] for t in taskq.list_tasks(20, owner="alice")] == [t_alice]
    assert [t["id"] for t in taskq.list_tasks(20, owner="bob")] == [t_bob]
    assert taskq.get_task(t_alice, owner="bob") is None
    assert taskq.get_task(t_alice, owner="alice")["status"] == "failed"
    assert os.path.isfile(os.path.join(home, "users", "alice", "tasks.json"))
    assert os.path.isfile(os.path.join(home, "users", "bob", "tasks.json"))
    # 日志也分目录
    assert os.path.isfile(os.path.join(home, "users", "alice", "task_logs", f"{t_alice}.log"))
