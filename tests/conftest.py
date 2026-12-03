r"""测试夹具：不用 pytest 的系统临时目录。

Windows 上 %TEMP%\pytest-of-<user> 可能被 ACL 卡住（尤其是被沙箱
进程创建过之后），导致 PermissionError。测试自己管理项目内的临时目录，
换机器、换目录都能跑。
"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard.config import load_job

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP_ROOT = os.path.join(PROJECT, "_tmp", "tests")

COLUMNS = ["row_id", "visit_id", "diag_seq", "patient_key", "dept_code",
           "diag_code", "diag_name", "visit_time", "doctor_hash", "amount",
           "gender", "visit_type", "region_code"]


@pytest.fixture()
def make_job():
    workdir = os.path.join(TMP_ROOT, uuid.uuid4().hex[:8])
    os.makedirs(workdir, exist_ok=True)

    def _make(name="t", rows=2000, shard_size=500, page_size=200, mode="upsert",
              tech=True, unique=True, commit="per_shard", page="keyset", empty="abort"):
        root = os.path.join(workdir, name)
        os.makedirs(os.path.join(root, "data"), exist_ok=True)
        cfg = {
            "name": name,
            "source": {"dsn": f"sqlite:///{root}/data/src.db", "table": "src_visit_diag"},
            "target": {"dsn": f"sqlite:///{root}/data/tgt.db", "table": "dwd_visit_diag"},
            "key": ["visit_id", "diag_seq"],
            "columns": COLUMNS,
            "shard": {"column": "row_id", "size": shard_size},
            "page": {"size": page_size, "mode": page},
            "write": {"mode": mode, "unique_key": unique, "tech_columns": tech,
                      "empty_source": empty},
            "commit": {"mode": commit},
            "run_dir": os.path.join(root, "runs"),
        }
        path = os.path.join(root, "job.yaml")
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
        return load_job(path)

    yield _make
    shutil.rmtree(workdir, ignore_errors=True)