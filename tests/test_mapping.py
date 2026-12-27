"""映射（字段 + 码值）测试：PostgreSQL 隔离 schema，覆盖转换/校验/端到端。"""
import os
from contextlib import closing
from decimal import Decimal

from syncguard import mapping as mp
from syncguard.db import Db

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "mapping")


def _setup_db(dsn: str, *statements: str) -> None:
    with closing(Db(dsn)) as db, db.transaction():
        for stmt in statements:
            db.execute(stmt)


def _spec(**kw):
    base = dict(
        path="", name="m",
        source_dsn="postgresql://unused",
        source_table="s",
        target_dsn="postgresql://unused",
        target_table="t",
        key=["id"],
        fields=[],
        run_dir=TMP,
    )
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


def test_code_map_hit_and_miss(pg_dst_dsn):
    _setup_db(
        pg_dst_dsn,
        "CREATE TABLE std_code_item ("
        "set_code TEXT, code TEXT, name TEXT, sort_no INTEGER, note TEXT)",
        "INSERT INTO std_code_item(set_code, code, name) "
        "VALUES ('GENDER','1','男'),('GENDER','2','女')",
    )
    spec = _spec(target_dsn=pg_dst_dsn, target_table="t", fields=[
        mp.FieldRule(target="id", type="text", source="id"),
        mp.FieldRule(target="gender_name", type="text", source="gender", code_map="GENDER"),
    ])
    assert spec.transform_row({"id": "a", "gender": "1"})["gender_name"] == "男"
    assert spec.transform_row({"id": "b", "gender": "9"})["gender_name"] is None
    assert spec.miss["GENDER"] == 1


def test_validate_detects_missing_source_column(pg_src_dsn, pg_dst_dsn):
    _setup_db(pg_src_dsn, "CREATE TABLE s (id TEXT, a TEXT)")
    _setup_db(pg_dst_dsn, "CREATE TABLE t (id TEXT)")
    spec = _spec(
        source_dsn=pg_src_dsn, source_table="s",
        target_dsn=pg_dst_dsn, target_table="t",
        key=["id"], fields=[
            mp.FieldRule(target="id", type="text", source="id"),
            mp.FieldRule(target="missing", type="text", source="nope"),
        ],
    )
    codes = {c["code"]: c["level"] for c in mp.validate(spec)}
    assert codes["M002"] == "FAIL"


def test_validate_key_can_be_renamed_but_not_const(pg_src_dsn, pg_dst_dsn):
    """主键允许改名直取（source != target），但不能是常量 / 拼接 / 码值映射。"""
    _setup_db(pg_src_dsn, "CREATE TABLE s (id TEXT, other TEXT)")
    _setup_db(pg_dst_dsn, "CREATE TABLE t (id TEXT, k TEXT)")
    spec = _spec(
        source_dsn=pg_src_dsn, source_table="s",
        target_dsn=pg_dst_dsn, target_table="t",
        key=["k"], fields=[
            mp.FieldRule(target="k", type="text", source="other"),
        ],
    )
    codes = {c["code"]: c["level"] for c in mp.validate(spec)}
    assert codes["M003"] == "PASS"

    spec_const = _spec(
        source_dsn=pg_src_dsn, source_table="s",
        target_dsn=pg_dst_dsn, target_table="t",
        key=["k"], fields=[
            mp.FieldRule(target="k", type="text", const="x", has_const=True),
        ],
    )
    codes2 = {c["code"]: c["level"] for c in mp.validate(spec_const)}
    assert codes2["M003"] == "FAIL"


def test_validate_detects_missing_code_set(pg_src_dsn, pg_dst_dsn):
    _setup_db(pg_src_dsn, "CREATE TABLE s (id TEXT, g TEXT)")
    _setup_db(
        pg_dst_dsn,
        "CREATE TABLE t (id TEXT)",
        "CREATE TABLE std_code_set ("
        "set_code TEXT PRIMARY KEY, set_name TEXT, standard_no TEXT)",
        "CREATE TABLE std_code_item (set_code TEXT, code TEXT, name TEXT)",
    )
    spec = _spec(
        source_dsn=pg_src_dsn, source_table="s",
        target_dsn=pg_dst_dsn, target_table="t",
        key=["id"], fields=[
            mp.FieldRule(target="id", type="text", source="id"),
            mp.FieldRule(target="g_name", type="text", source="g", code_map="NOPE"),
        ],
    )
    codes = {c["code"]: c["level"] for c in mp.validate(spec)}
    assert codes["M004"] == "FAIL"


def test_pg_mapping_end_to_end(pg_src_dsn, pg_dst_dsn):
    from syncguard import engine, standards as sd
    from syncguard.reconcile import reconcile
    from syncguard.simulator import generate

    with closing(Db(pg_src_dsn)) as src:
        generate(src, "src_visit_diag", 600, dirty=0.05)

    with closing(Db(pg_dst_dsn)) as dst:
        sd.ensure_standards(dst)
        sd.seed_standards(dst)

    spec = _spec(
        name="map_e2e",
        source_dsn=pg_src_dsn,
        source_table="src_visit_diag",
        target_dsn=pg_dst_dsn,
        target_table="dwd_map_e2e",
        key=["visit_id", "diag_seq"],
        shard_size=500,
        page_size=200,
        fields=[
            mp.FieldRule(target="visit_id", type="text", source="visit_id", not_null=True),
            mp.FieldRule(target="diag_seq", type="integer", source="diag_seq", not_null=True),
            mp.FieldRule(target="gender_name", type="text", source="gender",
                         code_map="GENDER"),
            mp.FieldRule(target="amount", type="numeric(12,2)", source="amount", cast=True),
            mp.FieldRule(target="src_system", type="text", const="outpatient",
                         has_const=True),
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


def test_validate_owner_and_create_permission(pg_src_dsn, pg_dst_dsn):
    """M007：目标表属主是当前账号 → PASS（带账号名）；目标表不存在但有建表权限 → PASS。"""
    _setup_db(pg_src_dsn, "CREATE TABLE s (id TEXT)")
    spec_missing = _spec(
        source_dsn=pg_src_dsn, source_table="s",
        target_dsn=pg_dst_dsn, target_table="t_new",
        key=["id"], fields=[mp.FieldRule(target="id", type="text", source="id")],
    )
    by = {c["code"]: c for c in mp.validate(spec_missing)}
    assert by["M005"]["level"] == "WARN"
    assert by["M007"]["level"] == "PASS" and "建表" in by["M007"]["message"]

    _setup_db(pg_dst_dsn, "CREATE TABLE t (id TEXT)")
    spec = _spec(
        source_dsn=pg_src_dsn, source_table="s",
        target_dsn=pg_dst_dsn, target_table="t",
        key=["id"], fields=[mp.FieldRule(target="id", type="text", source="id")],
    )
    by2 = {c["code"]: c for c in mp.validate(spec)}
    assert by2["M007"]["level"] == "PASS"
    assert "syncguard" in by2["M007"]["message"]


def test_validate_shard_column_must_be_integer(pg_src_dsn, pg_dst_dsn):
    """M008：分片列必须是整数列（引擎按整数区间切片：int(MIN(col))）。"""
    _setup_db(pg_src_dsn, "CREATE TABLE s (row_id INTEGER, visit_id TEXT, id TEXT)")
    _setup_db(pg_dst_dsn, "CREATE TABLE t (id TEXT)")
    base = dict(source_dsn=pg_src_dsn, source_table="s",
                target_dsn=pg_dst_dsn, target_table="t",
                key=["id"], fields=[mp.FieldRule(target="id", type="text", source="id")])
    ok = {c["code"]: c for c in mp.validate(_spec(shard_column="row_id", **base))}
    assert ok["M008"]["level"] == "PASS"
    bad = {c["code"]: c for c in mp.validate(_spec(shard_column="visit_id", **base))}
    assert bad["M008"]["level"] == "FAIL"
    assert "整数" in bad["M008"]["message"]
