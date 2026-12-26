"""数仓目录的权限 / 异常边界单测（不依赖真实 PostgreSQL）。"""
import pytest

from syncguard import catalog as cat


class _FakeDb:
    kind = "postgres"

    def __init__(self, fail_on: str | None = None, pgcode: str | None = None):
        self.fail_on = fail_on
        self.pgcode = pgcode
        self.executed: list[str] = []

    def one(self, sql, params=()):
        return None          # 对象都不存在 → dbprobe.apply_ddl 会去建

    def scalar(self, sql, params=()):
        return "syncguard" if "current_user" in sql else None

    def execute(self, sql, params=()):
        self.executed.append(sql)
        if self.fail_on and self.fail_on in sql:
            exc = RuntimeError("permission denied")
            exc.pgcode = self.pgcode
            raise exc


def test_ensure_catalog_creates_tables_and_comments():
    db = _FakeDb()
    cat.ensure_catalog(db)
    for ddl in cat.DDL:
        assert ddl in db.executed
    assert any(s.startswith("COMMENT ON TABLE ctl_catalog_snapshot") for s in db.executed)
    assert any(s.startswith("COMMENT ON COLUMN ctl_catalog_column.snap_id") for s in db.executed)


def test_ensure_catalog_tolerates_non_owner_comment_permission():
    db = _FakeDb(fail_on="COMMENT ON TABLE", pgcode="42501")
    cat.ensure_catalog(db)  # 不抛异常：控制表由 DBA 预建时，目录仍可读
    for ddl in cat.DDL:
        assert ddl in db.executed


def test_ensure_catalog_propagates_unexpected_comment_error():
    db = _FakeDb(fail_on="COMMENT ON TABLE", pgcode="42601")
    with pytest.raises(RuntimeError, match="permission denied"):
        cat.ensure_catalog(db)


def test_ensure_catalog_rejects_non_postgres():
    class _Other:
        kind = "mysql"

    with pytest.raises(RuntimeError, match="PostgreSQL"):
        cat.ensure_catalog(_Other())