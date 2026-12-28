"""v2.0.1 修复的回归用例。

覆盖这次改动里最容易回退的几处：
- 配置层标识符白名单（config.load_job）
- keyset 复合游标：分片列不唯一 + 同值组被 LIMIT 切开时不丢行
- localstore 跨进程锁：多进程读-改-写不丢更新
- 异步任务队列满 → TaskQueueFull
- 上传 zip 解压体积上限
- api_tasks 作业文件按白名单匹配
"""
import io
import multiprocessing as mp
import os
import queue
import uuid
import zipfile

import pytest
import yaml

from syncguard import engine
from syncguard import localstore
from syncguard import stdtables as st
from syncguard import taskq
from syncguard.config import ConfigError, load_job
from syncguard.db import Db
from syncguard.extract import iter_rows, plan_shards
from syncguard.simulator import generate
from webapp import api_tasks

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP_ROOT = os.path.join(PROJECT, "_tmp", "tests")

# ---------------- 配置层白名单 ----------------
def _mutate_yaml(src_path: str, out_path: str, mutate) -> str:
    with open(src_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    mutate(raw)
    with open(out_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f, allow_unicode=True, sort_keys=False)
    return out_path

def test_load_job_rejects_table_injection(make_job, tmp_path):
    cfg = make_job("bad_table")
    path = _mutate_yaml(cfg.path, str(tmp_path / "a.yaml"),
                        lambda raw: raw["source"].__setitem__("table", "src_visit_diag; DROP TABLE x"))
    with pytest.raises(ConfigError, match="source.table 不合法"):
        load_job(path)

def test_load_job_rejects_column_injection(make_job, tmp_path):
    cfg = make_job("bad_col")
    path = _mutate_yaml(cfg.path, str(tmp_path / "b.yaml"),
                        lambda raw: raw["columns"].append("amount) OR 1=1 --"))
    with pytest.raises(ConfigError, match="columns 里的字段 不合法"):
        load_job(path)

def test_load_job_rejects_bad_shard_column(make_job, tmp_path):
    cfg = make_job("bad_shard")
    path = _mutate_yaml(cfg.path, str(tmp_path / "c.yaml"),
                        lambda raw: raw["shard"].__setitem__("column", "row_id > 0"))
    # 既有校验会先报「不在 columns 中」，只要是 ConfigError 就算拦住
    with pytest.raises(ConfigError, match="shard.column"):
        load_job(path)

def test_load_job_still_accepts_schema_qualified_table(make_job, tmp_path):
    cfg = make_job("schema_ok")
    path = _mutate_yaml(cfg.path, str(tmp_path / "d.yaml"),
                        lambda raw: raw["source"].__setitem__("table", "sg_test.src_visit_diag"))
    assert load_job(path).source_table == "sg_test.src_visit_diag"

# ---------------- keyset 复合游标 ----------------
def test_keyset_duplicate_shard_column_keeps_every_row(make_job):
    """分片列换成重复值（diag_seq），且每页正好切开同值组 —— 旧实现会静默丢行。"""
    cfg = make_job("dup_keyset", rows=2000, shard_size=5000, page_size=7)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, 2000)
        # diag_seq 取值范围小且大量重复；用它做分片列即可复现「同值组被 LIMIT 切开」
        cfg.shard_column = "diag_seq"
        shards = plan_shards(src, cfg)
        assert shards, "应有分片"
        seen = []
        for sh in shards:
            for page in iter_rows(src, cfg, sh):
                seen.extend(r["row_id"] for r in page)
    finally:
        src.close()
    assert len(seen) == 2000, f"丢行：只读到 {len(seen)} 行"
    assert sorted(seen) == list(range(1, 2001))

# ---------------- localstore 跨进程 ----------------
def _bump(args):
    home, times = args
    os.environ["SYNCGUARD_HOME"] = home
    from syncguard import localstore as ls      # 子进程里按新 HOME 重新取路径
    for _ in range(times):
        ls.update_json("race.json", {"v": 0}, lambda d: {"v": d.get("v", 0) + 1})

def test_localstore_survives_multiple_processes(tmp_path):
    if os.name == "nt":
        ctx = mp.get_context("spawn")
    else:
        ctx = mp.get_context("fork")
    workdir = os.path.join(TMP_ROOT, uuid.uuid4().hex[:8])
    home = str(tmp_path)
    os.makedirs(workdir, exist_ok=True)
    os.environ["SYNCGUARD_HOME"] = home
    try:
        procs = [ctx.Process(target=_bump, args=((home, 40),)) for _ in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
            assert p.exitcode == 0, f"子进程退出码 {p.exitcode}"
        got = localstore.read_json("race.json", {})
    finally:
        os.environ.pop("SYNCGUARD_HOME", None)
    assert got.get("v") == 160, f"丢更新：期望 160，实际 {got}"

# ---------------- 任务队列上限 ----------------
def test_submit_raises_when_queue_full(monkeypatch, tmp_path):
    monkeypatch.setenv("SYNCGUARD_HOME", str(tmp_path))
    q = queue.Queue(maxsize=1)
    q.put(("busy", "job", str(tmp_path)))      # 先占满
    monkeypatch.setattr(taskq, "_Q", q)
    with pytest.raises(taskq.TaskQueueFull):
        taskq.submit("demo", str(tmp_path))
    state = localstore.read_json("tasks.json", {"tasks": {}})
    assert state["tasks"], "被拒绝的任务也应留一条 rejected 记录"
    assert list(state["tasks"].values())[0]["status"] == "rejected"

# ---------------- 上传 zip 体积 ----------------
def test_upload_rejects_oversized_zip(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.txt", b"\0" * (2 * 1024 * 1024))
    monkeypatch.setattr(st, "ZIP_MAX_UNCOMPRESSED", 1024)
    with pytest.raises(ValueError, match="解压后体积过大"):
        st.import_bytes("x.xlsx", buf.getvalue())

# ---------------- 作业文件白名单 ----------------
def test_task_job_file_rejects_weird_names(monkeypatch, tmp_path):
    jobs_dir = str(tmp_path)
    with open(os.path.join(jobs_dir, "ok.yaml"), "w", encoding="utf-8") as f:
        f.write("name: ok\n")
    monkeypatch.setattr(api_tasks, "JOBS_DIR", jobs_dir)
    assert api_tasks._job_file("ok") == os.path.join(jobs_dir, "ok.yaml")
    for bad in ("../ok", "a..b", "a/b", "a\\b", "ok:stream", "ok\x00", ""):
        assert api_tasks._job_file(bad) == "", f"应拒绝 {bad!r}"

# ---------------- 崩溃恢复后的回滚 ----------------
def test_rollback_after_crash_recovery_leaves_nothing(make_job):
    """重跑分片会留下「本批覆盖本批」的前镜像，回滚不能把它当旧值写回去。"""
    cfg = make_job("rb_crash", rows=1200, shard_size=400, page_size=100)
    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    try:
        generate(src, cfg.source_table, 1200)
    finally:
        src.close()
    batch_id = engine.prepare_batch(cfg, None, log=lambda *a, **k: None)
    with pytest.raises(engine.InjectedCrash):
        engine.run(cfg, batch_id=batch_id, fault="crash", fault_shard=2,
                   log=lambda *a, **k: None)
    engine.run(cfg, batch_id=batch_id, log=lambda *a, **k: None)   # 恢复
    res = engine.rollback(cfg, batch_id)
    tgt = Db(cfg.target_dsn)
    try:
        left = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}") or 0
    finally:
        tgt.close()
    assert res["restored"] == 0, f"同批重跑的前镜像不该被还原：{res}"
    assert left == 0, f"回滚后目标表应清空，实际剩 {left} 行"


def test_load_mapping_rejects_bad_identifiers(tmp_path):
    """映射规格也是手写 YAML（不走 config.load_job）：表名 / 字段名同样要过白名单。"""
    import copy

    from syncguard import mapping as mp

    base = {
        "name": "m",
        "source": {"dsn": "postgresql://u@h:5432/db", "table": "t_src"},
        "target": {"dsn": "postgresql://u@h:5432/db", "table": "t_dst"},
        "key": ["id"],
        "shard": {"column": "row_id", "size": 10},
        "fields": [{"target": "id", "source": "id", "type": "integer"}],
    }
    ok = str(tmp_path / "ok.yaml")
    with open(ok, "w", encoding="utf-8") as f:
        yaml.safe_dump(base, f, allow_unicode=True)
    assert mp.load_mapping(ok).name == "m"

    bad = copy.deepcopy(base)
    bad["target"]["table"] = "t_dst; DROP TABLE x"
    p2 = str(tmp_path / "bad_table.yaml")
    with open(p2, "w", encoding="utf-8") as f:
        yaml.safe_dump(bad, f, allow_unicode=True)
    with pytest.raises(ConfigError, match="target.table 不合法"):
        mp.load_mapping(p2)

    bad2 = copy.deepcopy(base)
    bad2["fields"][0]["target"] = "id) OR 1=1 --"
    p3 = str(tmp_path / "bad_field.yaml")
    with open(p3, "w", encoding="utf-8") as f:
        yaml.safe_dump(bad2, f, allow_unicode=True)
    with pytest.raises(ConfigError, match="fields.target 不合法"):
        mp.load_mapping(p3)
