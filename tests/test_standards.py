"""数据标准（码表）测试：使用 PostgreSQL 测试 schema。"""
import pytest

from syncguard import standards
from syncguard.db import Db
from syncguard.schema import BUSINESS_COLUMNS
from syncguard.simulator import generate


def test_every_code_set_has_standard_no():
    for s in standards.CODE_SETS:
        assert s["standard_no"], s["set_code"]
        assert s["standard_kind"] in ("国家标准", "卫生行业标准", "院内字典"), s["set_code"]
        assert s["items"], s["set_code"]
        codes = [i[0] for i in s["items"]]
        assert len(codes) == len(set(codes)), f"{s['set_code']} 码值重复"


def test_placeholder_set_is_marked_unverified():
    """没核实的码表必须标「待核对」，不允许冒充已核实。"""
    for s in standards.CODE_SETS:
        if s["verified"] == "已核实":
            continue
        assert "待核对" in s["verified"] or "标准号" in s["verified"], s["set_code"]


def test_field_standards_cover_all_business_columns():
    cols = [f["column"] for f in standards.FIELD_STANDARDS]
    assert cols == BUSINESS_COLUMNS
    cov = standards.coverage()
    assert cov["with_standard"] + cov["local"] == cov["total"]


def test_seed_is_idempotent(make_job):
    cfg = make_job(name="std")
    db = Db(cfg.source_dsn)
    n1 = standards.seed_standards(db)
    n2 = standards.seed_standards(db)
    assert n1 == n2
    total = db.scalar("SELECT COUNT(*) FROM std_code_item")
    assert total == n1
    assert db.scalar("SELECT COUNT(*) FROM std_code_set") == len(standards.CODE_SETS)


def test_clean_data_passes_and_unverified_is_warn(make_job):
    cfg = make_job(name="clean")
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, 500, dirty=0.0)
    standards.seed_standards(src)
    rep = standards.check_report(src, cfg.source_table)

    by_col = {f["column"]: f for f in rep["fields"]}
    assert by_col["gender"]["status"] == "PASS"
    assert by_col["gender"]["rate"] == 100.0
    assert by_col["region_code"]["status"] == "PASS"
    # 标准码值还没核实：只统计，不能判 PASS 也不能判 FAIL
    assert by_col["visit_type"]["status"] == "WARN"
    assert rep["fail"] == 0


def test_dirty_codes_are_caught(make_job):
    cfg = make_job(name="dirty")
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, 500, dirty=1.0)
    standards.seed_standards(src)
    rep = standards.check_report(src, cfg.source_table)

    by_col = {f["column"]: f for f in rep["fields"]}
    assert by_col["gender"]["status"] == "FAIL"
    assert by_col["region_code"]["status"] == "FAIL"
    assert rep["fail"] == 2
    assert rep["unmatched_rows"] > 0
    assert rep["unmatched_pct"] > 0
    # 脏码要能给出样本，否则排查不了
    assert by_col["gender"]["samples"] or by_col["region_code"]["samples"]


def test_field_without_standard_is_skipped(make_job):
    cfg = make_job(name="noset")
    src = Db(cfg.source_dsn)
    generate(src, cfg.source_table, 100)
    standards.seed_standards(src)
    rep = standards.check_report(src, cfg.source_table)
    by_col = {f["column"]: f for f in rep["fields"]}
    assert by_col["visit_id"]["status"] == "-"
    assert by_col["dept_code"]["status"] == "-"


def test_std_view_created_on_postgres(make_job):
    from syncguard import engine

    cfg = make_job(name="view")
    engine.init_all(cfg, force=True)
    db = Db(cfg.target_dsn)
    try:
        assert standards.ensure_std_view(db, cfg.target_table) is True
    finally:
        db.close()


def test_check_report_on_missing_table_does_not_raise(make_job):
    cfg = make_job(name="missing")
    db = Db(cfg.source_dsn)
    standards.seed_standards(db)
    rep = standards.check_report(db, "no_such_table")
    assert rep["fail"] == 0
    assert all(f["status"] in ("INFO", "-") for f in rep["fields"])

class _FakePGDb:
    """只模拟 ensure_standards 用到的 PG 元数据查询与执行行为。"""
    kind = "postgres"

    def __init__(self, existing: bool = True, fail_comment: bool = False, fail_alter: bool = False):
        self.existing = existing
        self.fail_comment = fail_comment
        self.fail_alter = fail_alter
        self.executed: list[str] = []

    def one(self, sql, params=()):
        """dbprobe.relation()：existing=True 时假装这些对象是 codex 建的（非属主）。"""
        if not self.existing:
            return None
        return {"schema": "public", "name": params[0] if params else "",
                "kind": "r", "owner": "codex", "is_owner": False, "oid": 1}

    def scalar(self, sql, params=()):
        if "current_user" in sql:
            return "syncguard"
        if "to_regclass" in sql:
            return 1 if self.existing else None
        return None

    def execute(self, sql, params=()):
        self.executed.append(sql)
        if self.fail_comment and sql.startswith("COMMENT"):
            exc = RuntimeError("must be owner")
            exc.pgcode = "42501"
            raise exc
        if self.fail_alter and sql.startswith("ALTER TABLE"):
            exc = RuntimeError("must be owner")
            exc.pgcode = "42501"
            raise exc
        return None


def test_ensure_standards_non_owner_skips_existing_ddl_and_comments():
    db = _FakePGDb(existing=True, fail_comment=True)
    standards.ensure_standards(db)  # 控制表由 DBA 预建时，读取不应被 42501 阻断
    assert not any(sql.startswith("CREATE INDEX") for sql in db.executed)
    assert not any(sql.startswith("ALTER TABLE") for sql in db.executed)
    assert any(sql.startswith("COMMENT ON TABLE std_code_set") for sql in db.executed)


def test_ensure_standards_missing_objects_still_created():
    db = _FakePGDb(existing=False)
    standards.ensure_standards(db)
    assert any(sql.startswith("CREATE INDEX IF NOT EXISTS ix_std_item_set") for sql in db.executed)
    assert any(sql.startswith("ALTER TABLE std_code_set ADD COLUMN IF NOT EXISTS standard_kind")
               for sql in db.executed)


def test_ensure_standards_missing_column_without_privilege_raises():
    db = _FakePGDb(existing=False, fail_alter=True)
    with pytest.raises(RuntimeError, match="属主"):
        standards.ensure_standards(db)