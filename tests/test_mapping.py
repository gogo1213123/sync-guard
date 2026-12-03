"""映射（字段 + 码值）测试。"""
import os
import uuid
from decimal import Decimal

import pytest

from syncguard import mapping as mp
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "mapping")
os.makedirs(TMP, exist_ok=True)
SRC = os.environ.get("SYNCGUARD_PG_SRC")
DST = os.environ.get("SYNCGUARD_PG_DST")


def _sqlite(name: str, ddls: list[str]):
    path = os.path.join(TMP, f"{uuid.uuid4().hex[:6]}_{name}.db")
    dsn = "sqlite:///" + path
    db = Db(dsn)
    for d in ddls:
        db.execute(d)
    return db, dsn


def _spec(**kw):
    base = dict(path="", name="m", source_dsn="sqlite:///:memory:", source_table="s",
                target_dsn="sqlite:///:memory:", target_table="t", key=["id"],
                fields=[], run_dir=TMP)
    base.update(kw)
    return mp.MappingSpec(**base)


def test_transform_all_kinds():
    spec = _spec(fields=[
        mp.FieldRule(target="id", type="integer", source="id", cast=True),
        mp.FieldRule(target="name", type="text", source="name"),
        mp.FieldRule(target="tag", type="text", const="X", has_const=True),
        mp.FieldRule(target="full", type="text", concat=["a", "b"], sep="-"),
        mp.FieldRule(target="amt", type="numeric(12,2)", source="amt", cast=True),
    ])
    out = spec.transform_row({"id": "7", "name": "n", "a": "1", "b": "2", "amt": "3.50"})
    assert out["id"] == 7
    assert out["tag"] == "X"
    assert out["full"] == "1-2"
    assert out["amt"] == Decimal("3.50")


def test_code_map_hit_and_miss():
    db, dsn = _sqlite("std", [
        "CREATE TABLE std_code_item (set_code TEXT, code TEXT, name TEXT, sort_no INTEGER, note TEXT)",
        "INSERT INTO std_code_item(set_code, code, name) VALUES ('GENDER','1','男'),('GENDER','2','女')",
    ])
    spec = _spec(target_dsn=dsn, target_table="t", fields=[
        mp.FieldRule(target="id", type="text", source="id"),
        mp.FieldRule(target="gender_name", type="text", source="gender", code_map="GENDER"),
    ])
    assert spec.transform_row({"id": "a", "gender": "1"})["gender_name"] == "男"
    assert spec.transform_row({"id": "b", "gender": "9"})["gender_name"] is None
    assert spec.miss["GENDER"] == 1


def test_validate_detects_missing_source_column():
    src_db, src_dsn = _sqlite("vsrc", ["CREATE TABLE s (id TEXT, a TEXT)"])
    tgt_db, tgt_dsn = _sqlite("vtgt", ["CREATE TABLE t (id TEXT)"])
    spec = _spec(source_dsn=src_dsn, source_table="s", target_dsn=tgt_dsn, target_table="t",
                 key=["id"], fields=[
                     mp.FieldRule(target="id", type="text", source="id"),
                     mp.FieldRule(target="missing", type="text", source="nope"),
                 ])
    codes = {c["code"]: c["level"] for c in mp.validate(spec)}
    assert codes["M002"] == "FAIL"


def test_validate_detects_non_direct_key():
    src_db, src_dsn = _sqlite("ksrc", ["CREATE TABLE s (id TEXT, other TEXT)"])
    tgt_db, tgt_dsn = _sqlite("ktgt", ["CREATE TABLE t (id TEXT, k TEXT)"])
    spec = _spec(source_dsn=src_dsn, source_table="s", target_dsn=tgt_dsn, target_table="t",
                 key=["k"], fields=[
                     mp.FieldRule(target="k", type="text", source="other"),
                 ])
    codes = {c["code"]: c["level"] for c in mp.validate(spec)}
    assert codes["M003"] == "FAIL"


def test_validate_detects_missing_code_set():
    src_db, src_dsn = _sqlite("csrc", ["CREATE TABLE s (id TEXT, g TEXT)"])
    tgt_db, tgt_dsn = _sqlite("ctgt", [
        "CREATE TABLE t (id TEXT)",
        "CREATE TABLE std_code_set (set_code TEXT PRIMARY KEY, set_name TEXT, standard_no TEXT)",
        "CREATE TABLE std_code_item (set_code TEXT, code TEXT, name TEXT)",
    ])
    spec = _spec(source_dsn=src_dsn, source_table="s", target_dsn=tgt_dsn, target_table="t",
                 key=["id"], fields=[
                     mp.FieldRule(target="id", type="text", source="id"),
                     mp.FieldRule(target="g_name", type="text", source="g", code_map="NOPE"),
                 ])
    codes = {c["code"]: c["level"] for c in mp.validate(spec)}
    assert codes["M004"] == "FAIL"


@pytest.mark.skipif(not (SRC and DST), reason="未设置 SYNCGUARD_PG_SRC / SYNCGUARD_PG_DST")
def test_pg_mapping_end_to_end():
    from syncguard import engine, standards as sd
    from syncguard.reconcile import reconcile
    from syncguard.simulator import generate

    src = Db(SRC)
    src.execute("DROP TABLE IF EXISTS src_visit_diag")
    generate(src, "src_visit_diag", 600, dirty=0.05)

    dst = Db(DST)
    sd.ensure_standards(dst)
    sd.seed_standards(dst)

    spec = _spec(
        name="map_e2e", source_dsn=SRC, source_table="src_visit_diag",
        target_dsn=DST, target_table="dwd_map_e2e", key=["visit_id", "diag_seq"],
        shard_size=500, page_size=200,
        fields=[
            mp.FieldRule(target="visit_id", type="text", source="visit_id", not_null=True),
            mp.FieldRule(target="diag_seq", type="integer", source="diag_seq", not_null=True),
            mp.FieldRule(target="gender_name", type="text", source="gender", code_map="GENDER"),
            mp.FieldRule(target="amount", type="numeric(12,2)", source="amount", cast=True),
            mp.FieldRule(target="src_system", type="text", const="outpatient", has_const=True),
        ],
    )
    fails = [c for c in mp.validate(spec) if c["level"] == "FAIL"]
    assert not fails, fails

    cfg = spec.to_job()
    engine.init_all(cfg, create_source=False, force=True)
    spec.miss.clear()
    stats = engine.run(cfg, log=lambda *a, **k: None)
    assert stats["written"] == 600
    assert spec.miss.get("GENDER", 0) > 0, "dirty 数据应当产生码值未命中"

    res = reconcile(cfg, write_report=False)
    assert res["passed"], [l for l in res["layers"] if l["status"] == "FAIL"]

    dst.execute("DROP TABLE IF EXISTS dwd_map_e2e")