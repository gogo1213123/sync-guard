"""对照实验矩阵（SQLite / PostgreSQL 通用）。

把"批次标识 + 分片提交 + 幂等写"拆成单变量对照，每个场景都真实地杀一次进程，
再按最常见的运维动作恢复，最后直接查库统计。

    python experiments/run_matrix.py                 # SQLite
    python experiments/run_matrix.py --backend pg    # PostgreSQL（需先设 PGPASSWORD）

输出：experiments/results/matrix[_pg].md 与 .csv
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
import time
from collections import Counter

import yaml

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)

from syncguard.config import load_job      # noqa: E402
from syncguard.db import Db                # noqa: E402

BACKEND = "sqlite"
ROWS = 30000
SHARD = 5000
CRASH_SHARD = 3
WORK = os.path.join(PROJECT, "experiments", "_work")
RESULTS = os.path.join(PROJECT, "experiments", "results")

PG_SRC = os.environ.get("SYNCGUARD_PG_SRC", "postgresql://syncguard@127.0.0.1:5432/syncguard_src")
PG_DST = os.environ.get("SYNCGUARD_PG_DST", "postgresql://syncguard@127.0.0.1:5432/syncguard_dst")

COLUMNS = ["row_id", "visit_id", "diag_seq", "patient_key", "dept_code",
           "diag_code", "diag_name", "visit_time", "doctor_hash", "amount"]

SCENARIOS = [
    ("S1", "单事务 · 无批次列 · 追加写", "single", False, "insert", False, "full_rerun"),
    ("S2", "分片提交 · 无批次列 · 追加写", "per_shard", False, "insert", False, "full_rerun"),
    ("S3", "分片提交 · 批次列 · 追加写", "per_shard", True, "insert", False, "resume"),
    ("S4", "分片提交 · 批次列 · UPSERT", "per_shard", True, "upsert", True, "resume"),
]
RERUN3 = [
    ("S5", "重复执行 3 次 · 追加写（无唯一键）", True, "insert", False),
    ("S6", "重复执行 3 次 · UPSERT（唯一键）", True, "upsert", True),
]


def dsn_pair(root: str) -> tuple[str, str]:
    if BACKEND == "pg":
        return PG_SRC, PG_DST
    return f"sqlite:///{root}/data/src.db", f"sqlite:///{root}/data/tgt.db"


def write_job(root: str, commit: str, tech: bool, mode: str, unique: bool) -> str:
    src_dsn, dst_dsn = dsn_pair(root)
    cfg = {
        "name": "matrix",
        "source": {"dsn": src_dsn, "table": "src_visit_diag"},
        "target": {"dsn": dst_dsn, "table": "dwd_visit_diag"},
        "key": ["visit_id", "diag_seq"],
        "columns": COLUMNS,
        "shard": {"column": "row_id", "size": SHARD},
        "page": {"size": 1000, "mode": "keyset"},
        "write": {"mode": mode, "unique_key": unique, "tech_columns": tech, "empty_source": "abort"},
        "commit": {"mode": commit},
        "run_dir": f"{root}/runs",
    }
    path = os.path.join(root, "job.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    return path


def sh(*args, check=True) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, "-m", "syncguard", *args], cwd=PROJECT,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env)
    if check and p.returncode not in (0, 4):
        raise SystemExit(f"命令失败 {args}\n{p.stdout}\n{p.stderr}")
    return p


def measure(cfg_path: str) -> dict:
    cfg = load_job(cfg_path)
    src, tgt = Db(cfg.source_dsn), Db(cfg.target_dsn)
    key_sql = ", ".join(cfg.key)
    src_keys = {tuple(r[c] for c in cfg.key)
                for r in src.stream(f"SELECT {key_sql} FROM {cfg.source_table}")}
    tgt_keys: Counter = Counter()
    for r in tgt.stream(f"SELECT {key_sql} FROM {cfg.target_table}"):
        tgt_keys[tuple(r[c] for c in cfg.key)] += 1
    total = sum(tgt_keys.values())
    return {
        "source_rows": len(src_keys),
        "target_rows": total,
        "distinct_keys": len(tgt_keys),
        "duplicate_rows": total - len(tgt_keys),
        "missing_rows": len(src_keys - set(tgt_keys)),
    }


def _fresh(sid: str, commit, tech, mode, unique) -> str:
    root = os.path.join(WORK, BACKEND, sid)
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    return write_job(root, commit, tech, mode, unique)


def run_scenario(sid, title, commit, tech, mode, unique, action):
    job = _fresh(sid, commit, tech, mode, unique)
    sh("init", "--job", job, "--force")
    sh("gen", "--job", job, "--rows", str(ROWS))
    sh("run", "--job", job, "--fault", "hard-exit", "--fault-shard", str(CRASH_SHARD), check=False)
    after_crash = measure(job)["target_rows"]

    t0 = time.perf_counter()
    if action == "resume":
        from syncguard import control
        cfg = load_job(job)
        bid = control.latest_batch(Db(cfg.target_dsn), cfg.name)["batch_id"]
        sh("run", "--job", job, "--batch", bid)
        reread = ROWS - after_crash if tech else ROWS
    else:
        sh("run", "--job", job)
        reread = ROWS
    secs = time.perf_counter() - t0

    m = measure(job)
    m.update({"id": sid, "title": title, "commit": commit, "tech": tech, "mode": mode,
              "unique": unique, "action": action, "rows_after_crash": after_crash,
              "reread_rows": reread, "recovery_seconds": round(secs, 2),
              "can_locate": "是" if tech else "否", "can_rollback": "是" if tech else "否"})
    print(f"  {sid} 完成：崩溃后落库 {after_crash}，最终 {m['target_rows']}，"
          f"重复 {m['duplicate_rows']}，缺失 {m['missing_rows']}，重读 {reread}")
    return m


def run_repeat(sid, title, tech, mode, unique):
    job = _fresh(sid, "per_shard", tech, mode, unique)
    sh("init", "--job", job, "--force")
    sh("gen", "--job", job, "--rows", str(ROWS))
    for _ in range(3):
        sh("run", "--job", job)
    m = measure(job)
    m.update({"id": sid, "title": title, "commit": "per_shard", "tech": tech, "mode": mode,
              "unique": unique, "action": "rerun_x3", "rows_after_crash": "-",
              "reread_rows": ROWS * 3, "recovery_seconds": 0,
              "can_locate": "是" if tech else "否", "can_rollback": "是" if tech else "否"})
    print(f"  {sid} 完成：重复执行 3 次后 {m['target_rows']} 行，重复 {m['duplicate_rows']}")
    return m


def to_markdown(rows: list[dict]) -> str:
    head = ("| 场景 | 设计 | 崩溃后已落库 | 恢复动作 | 恢复重读行 | 最终行数 | 重复行 | 缺失行 | 可按批次定位 | 可按批次回滚 |\n"
            "|---|---|---:|---|---:|---:|---:|---:|:---:|:---:|\n")
    name = {"full_rerun": "重跑全量", "resume": "断点续跑", "rerun_x3": "连续跑 3 次"}
    out = []
    for r in rows:
        out.append(f"| {r['id']} | {r['title']} | {r['rows_after_crash']} | {name[r['action']]} | "
                   f"{r['reread_rows']} | {r['target_rows']} | {r['duplicate_rows']} | "
                   f"{r['missing_rows']} | {r['can_locate']} | {r['can_rollback']} |")
    return head + "\n".join(out) + "\n"


def main():
    global BACKEND, ROWS
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["sqlite", "pg"], default="sqlite")
    ap.add_argument("--rows", type=int, default=30000)
    a = ap.parse_args()
    BACKEND, ROWS = a.backend, a.rows
    suffix = "" if BACKEND == "sqlite" else "_pg"

    os.makedirs(WORK, exist_ok=True)
    os.makedirs(RESULTS, exist_ok=True)
    print(f"后端 {BACKEND}：{ROWS} 行 / 分片 {SHARD} 行 / 在第 {CRASH_SHARD} 个分片数据提交后强杀")

    rows = []
    print("[A] 崩溃恢复")
    for s in SCENARIOS:
        rows.append(run_scenario(*s))
    print("[B] 重复执行")
    for s in RERUN3:
        rows.append(run_repeat(*s))

    md = to_markdown(rows)
    label = "SQLite" if BACKEND == "sqlite" else "PostgreSQL 18"
    with open(os.path.join(RESULTS, f"matrix{suffix}.md"), "w", encoding="utf-8") as f:
        f.write(f"# 实验矩阵（{label}，{ROWS} 行，崩溃点=分片 {CRASH_SHARD} 数据提交后）\n\n" + md)
    with open(os.path.join(RESULTS, f"matrix{suffix}.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("\n" + md)
    print(f"结果已写入 {RESULTS}")


if __name__ == "__main__":
    main()