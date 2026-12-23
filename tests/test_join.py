"""融合中间层（join.py）测试：两表等值关联（左表 / 右表可跨库）。"""
import os
import shutil
import uuid

import pytest
import yaml

from syncguard import join as jn
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "join")


def _job(how="left", columns=None, on=None):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    la = os.path.join(d, "left.db")
    rb = os.path.join(d, "right.db")
    tg = os.path.join(d, "target.db")
    db = Db(f"sqlite:///{la}")
    db.execute("CREATE TABLE t_left (id INTEGER, pid TEXT, amount REAL)")
    db.bulk_write("INSERT INTO t_left (id, pid, amount)", "", 3,
                  [(1, "P1", 10.0), (2, "P1", 20.0), (3, "P3", 5.0)])
    db.close()
    db = Db(f"sqlite:///{rb}")
    db.execute("CREATE TABLE t_right (vid TEXT, hgb REAL)")
    db.bulk_write("INSERT INTO t_right (vid, hgb)", "", 2, [("P1", 120.0), ("P2", 130.0)])
    db.close()
    spec = {
        "name": "join_t", "kind": "join", "layer": "融合中间层",
        "left": {"dsn": f"sqlite:///{la}", "table": "t_left", "alias": "l"},
        "right": {"dsn": f"sqlite:///{rb}", "table": "t_right", "alias": "r"},
        "on": on or ["pid", "vid"], "how": how,
        "columns": columns or ["l.id", "l.pid", "l.amount", "r.hgb"],
        "target": {"dsn": f"sqlite:///{tg}", "table": "t_join"},
    }
    path = os.path.join(d, "join.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(spec, f, allow_unicode=True, sort_keys=False)
    return path, tg


def test_join_left_and_inner():
    path, tg = _job(how="left")
    d1 = os.path.dirname(path)
    path2, tg2 = _job(how="inner")
    d2 = os.path.dirname(path2)
    try:
        job = jn.load_join_job(path)
        assert job.left.alias == "l" and job.right.alias == "r"
        r = jn.run(job)
        assert r["rows"] == 3 and r["table"] == "t_join"        # P1 × 2 + P3（右表缺 → NULL）
        db = Db(f"sqlite:///{tg}")
        rows = db.rows("SELECT id, pid, amount, hgb FROM t_join ORDER BY id")
        db.close()
        assert [x["hgb"] for x in rows] == [120.0, 120.0, None]
        assert jn.run(job)["rows"] == 3                          # 重跑幂等

        job2 = jn.load_join_job(path2)
        assert jn.run(job2)["rows"] == 2                         # inner：只剩 P1 两行
        db = Db(f"sqlite:///{tg2}")
        assert db.scalar("SELECT count(*) FROM t_join") == 2
        db.close()
    finally:
        shutil.rmtree(d1, ignore_errors=True)
        shutil.rmtree(d2, ignore_errors=True)


def test_join_rejects_bad_config():
    for kwargs in ({"columns": ["l.id", "x.hgb"]}, {"on": ["pid"]}, {"how": "full"}):
        path, _ = _job(**kwargs)
        try:
            with pytest.raises(jn.JoinError):
                jn.load_join_job(path)
        finally:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
