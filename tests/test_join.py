"""融合中间层（join.py）测试：两表等值关联（左表 / 右表可跨库）。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import join as jn
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "tests")


@pytest.fixture()
def workdir():
    d = os.path.join(TMP, "join_" + uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _seed_tables(pg_src_dsn, pg_dst_dsn):
    left = Db(pg_src_dsn)
    try:
        left.execute("DROP TABLE IF EXISTS t_left")
        left.execute("CREATE TABLE t_left (id INTEGER, pid TEXT, amount DOUBLE PRECISION)")
        left.bulk_write(
            "INSERT INTO t_left (id, pid, amount)", "", 3,
            [(1, "P1", 10.0), (2, "P1", 20.0), (3, "P3", 5.0)],
        )
    finally:
        left.close()
    right = Db(pg_dst_dsn)
    try:
        right.execute("DROP TABLE IF EXISTS t_right")
        right.execute("CREATE TABLE t_right (vid TEXT, hgb DOUBLE PRECISION)")
        right.bulk_write(
            "INSERT INTO t_right (vid, hgb)", "", 2,
            [("P1", 120.0), ("P2", 130.0)],
        )
    finally:
        right.close()


@pytest.fixture()
def make_join_job(workdir, pg_src_dsn, pg_dst_dsn):
    def _make(how="left", columns=None, on=None):
        _seed_tables(pg_src_dsn, pg_dst_dsn)
        d = os.path.join(workdir, uuid.uuid4().hex[:8])
        os.makedirs(d, exist_ok=True)
        spec = {
            "name": "join_t", "kind": "join", "layer": "融合中间层",
            "left": {"dsn": pg_src_dsn, "table": "t_left", "alias": "l"},
            "right": {"dsn": pg_dst_dsn, "table": "t_right", "alias": "r"},
            "on": on or ["pid", "vid"], "how": how,
            "columns": columns or ["l.id", "l.pid", "l.amount", "r.hgb"],
            "target": {"dsn": pg_dst_dsn, "table": "t_join"},
        }
        path = os.path.join(d, "join.yaml")
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
        return path, pg_dst_dsn
    return _make


def test_join_left_and_inner(make_join_job):
    path, target_dsn = make_join_job(how="left")
    path2, target_dsn2 = make_join_job(how="inner")
    job = jn.load_join_job(path)
    assert job.left.alias == "l" and job.right.alias == "r"
    r = jn.run(job)
    assert r["rows"] == 3 and r["table"] == "t_join"        # P1 × 2 + P3（右表缺 → NULL）
    db = Db(target_dsn)
    try:
        rows = db.rows("SELECT id, pid, amount, hgb FROM t_join ORDER BY id")
    finally:
        db.close()
    assert [x["hgb"] for x in rows] == [120.0, 120.0, None]
    assert jn.run(job)["rows"] == 3                          # 重跑幂等

    job2 = jn.load_join_job(path2)
    assert jn.run(job2)["rows"] == 2                         # inner：只剩 P1 两行
    db = Db(target_dsn2)
    try:
        assert db.scalar("SELECT count(*) FROM t_join") == 2
    finally:
        db.close()


def test_join_rejects_bad_config(make_join_job):
    for kwargs in ({"columns": ["l.id", "x.hgb"]}, {"on": ["pid"]}, {"how": "full"}):
        path, _ = make_join_job(**kwargs)
        with pytest.raises(jn.JoinError):
            jn.load_join_job(path)