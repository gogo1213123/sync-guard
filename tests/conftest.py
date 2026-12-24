r"""测试夹具：统一使用 PostgreSQL 的隔离 schema `sg_test`。

本地 / CI 都必须先设置：
    SYNCGUARD_PG_SRC = postgresql://syncguard@127.0.0.1:5432/syncguard_src
    SYNCGUARD_PG_DST = postgresql://syncguard@127.0.0.1:5432/syncguard_dst
并在两个 database 中提前建好 schema（默认 sg_test；可通过 SYNCGUARD_TEST_SCHEMA 覆盖）：
    CREATE SCHEMA IF NOT EXISTS sg_test;
    GRANT USAGE, CREATE ON SCHEMA sg_test TO syncguard;

测试期间只操作 sg_test 内的对象，不碰 public 演示库。Windows 上 %TEMP% 可能被 ACL 卡住，
运行目录仍放在仓库内 _tmp/tests 下。
"""
import os
import shutil
import uuid
import urllib.parse

import pytest
import yaml

from syncguard.config import load_job
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP_ROOT = os.path.join(PROJECT, "_tmp", "tests")

PG_SRC = os.environ.get("SYNCGUARD_PG_SRC")
PG_DST = os.environ.get("SYNCGUARD_PG_DST")
TEST_SCHEMA = os.environ.get("SYNCGUARD_TEST_SCHEMA", "sg_test")

COLUMNS = ["row_id", "visit_id", "diag_seq", "patient_key", "dept_code",
           "diag_code", "diag_name", "visit_time", "doctor_hash", "amount",
           "gender", "visit_type", "region_code"]


def _with_search_path(dsn: str, schema: str) -> str:
    sep = "&" if "?" in dsn else "?"
    return f"{dsn}{sep}options=-csearch_path%3D{urllib.parse.quote(schema, safe='')}"


def _require_pg():
    if not (PG_SRC and PG_DST):
        pytest.exit(
            "需要设置 SYNCGUARD_PG_SRC / SYNCGUARD_PG_DST 才能运行测试（见 README 的 PostgreSQL 准备步骤）",
            returncode=2,
        )


def _require_schema():
    _require_pg()
    for label, dsn in (("SRC", PG_SRC), ("DST", PG_DST)):
        try:
            db = Db(dsn)
        except Exception as e:
            pytest.exit(f"无法连接测试库 {label}：{e}", returncode=2)
        try:
            ok = db.scalar(
                "SELECT 1 FROM information_schema.schemata WHERE schema_name = ?",
                (TEST_SCHEMA,),
            )
        finally:
            db.close()
        if not ok:
            pytest.exit(
                f"测试库 {label} 缺少 schema {TEST_SCHEMA}；请先执行："
                f"CREATE SCHEMA IF NOT EXISTS {TEST_SCHEMA}; "
                f"GRANT USAGE, CREATE ON SCHEMA {TEST_SCHEMA} TO syncguard;",
                returncode=2,
            )


def _drop_schema_objects(schema_dsn: str):
    db = Db(schema_dsn)
    try:
        rows = db.rows(
            "SELECT table_name, table_type FROM information_schema.tables "
            "WHERE table_schema = ? ORDER BY table_type DESC, table_name",
            (TEST_SCHEMA,),
        )
        for r in rows:
            kind = "VIEW" if "VIEW" in str(r["table_type"]).upper() else "TABLE"
            name = str(r["table_name"]).replace('"', '""')
            db.execute(f'DROP {kind} IF EXISTS "{TEST_SCHEMA}"."{name}" CASCADE')
    finally:
        db.close()


@pytest.fixture(scope="session", autouse=True)
def pg_schema():
    _require_schema()
    yield


@pytest.fixture(scope="session")
def pg_src_dsn() -> str:
    return _with_search_path(PG_SRC, TEST_SCHEMA)


@pytest.fixture(scope="session")
def pg_dst_dsn() -> str:
    return _with_search_path(PG_DST, TEST_SCHEMA)


@pytest.fixture(autouse=True)
def clean_pg_schema(pg_schema):
    _drop_schema_objects(_with_search_path(PG_SRC, TEST_SCHEMA))
    _drop_schema_objects(_with_search_path(PG_DST, TEST_SCHEMA))
    yield
    _drop_schema_objects(_with_search_path(PG_SRC, TEST_SCHEMA))
    _drop_schema_objects(_with_search_path(PG_DST, TEST_SCHEMA))


@pytest.fixture()
def make_job(pg_src_dsn, pg_dst_dsn):
    workdir = os.path.join(TMP_ROOT, uuid.uuid4().hex[:8])
    os.makedirs(workdir, exist_ok=True)

    def _make(name="t", rows=2000, shard_size=500, page_size=200, mode="upsert",
              tech=True, unique=True, commit="per_shard", page="keyset", empty="abort"):
        root = os.path.join(workdir, name)
        os.makedirs(root, exist_ok=True)
        cfg = {
            "name": name,
            "source": {"dsn": pg_src_dsn, "table": "src_visit_diag"},
            "target": {"dsn": pg_dst_dsn, "table": "dwd_visit_diag"},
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