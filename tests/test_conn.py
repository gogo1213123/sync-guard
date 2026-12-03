"""连接档案测试。"""
import json
import os
import shutil
import uuid

import pytest

from syncguard import cli, connstore as cs

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(PROJECT, "_tmp", "conn")


@pytest.fixture()
def store_home(monkeypatch):
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    monkeypatch.setenv("SYNCGUARD_HOME", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_add_list_find_remove(store_home):
    p = cs.add("pg_x", "postgresql://u@127.0.0.1:5432/db", note="本地")
    assert p.store == "local"
    assert os.path.exists(os.path.join(store_home, "connections.yaml"))

    names = [x.name for x in cs.all_profiles()]
    assert "pg_x" in names
    assert cs.find("pg_x").dsn == "postgresql://u@127.0.0.1:5432/db"

    cs.remove("pg_x")
    with pytest.raises(cs.ConnError):
        cs.find("pg_x")


def test_add_rejects_password_in_dsn(store_home):
    with pytest.raises(cs.ConnError) as e:
        cs.add("bad", "postgresql://u:secret@127.0.0.1:5432/db")
    assert "密码" in str(e.value)
    # 文件不应该被创建
    assert not os.path.exists(os.path.join(store_home, "connections.yaml"))


def test_add_rejects_unknown_scheme(store_home):
    from syncguard import dialect as dg
    with pytest.raises(dg.DialectError):
        cs.add("ora", "oracle://u@h:1521/db")


def test_duplicate_requires_force(store_home):
    cs.add("dup", "postgresql://u@h:5432/db")
    with pytest.raises(cs.ConnError):
        cs.add("dup", "postgresql://u@h:5432/other")
    p = cs.add("dup", "postgresql://u@h:5432/other", overwrite=True)
    assert p.dsn.endswith("/other")
    assert len([x for x in cs.all_profiles() if x.name == "dup"]) == 1


def test_local_overrides_repo(store_home):
    # 仓库里本来就有 demo_sqlite（store=repo）
    assert cs.find("demo_sqlite").store == "repo"
    cs.add("demo_sqlite", "sqlite:///D:/tmp/local.db", overwrite=True)
    hit = cs.find("demo_sqlite")
    assert hit.store == "local"
    assert hit.dsn.endswith("local.db")


def test_with_password_is_masked():
    dsn = "postgresql://syncguard@127.0.0.1:5432/db"
    injected = cs.with_password(dsn, "p@ss word")
    assert injected.startswith("postgresql://syncguard:")
    from syncguard import dialect as dg
    masked = dg.mask_dsn(injected)
    assert "p@ss" not in masked and "***" in masked
    assert masked.endswith("@127.0.0.1:5432/db")


def test_cli_conn_list_json(store_home, capsys):
    cs.add("pg_json", "postgresql://u@127.0.0.1:5432/db", note="x")
    rc = cli.main(["conn", "list", "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    data = json.loads(out[out.index("["):])
    names = {d["name"] for d in data}
    assert "pg_json" in names and "demo_sqlite" in names
    assert all("password" not in d for d in data)


def test_cli_conn_add_rejects_password(store_home, capsys):
    rc = cli.main(["conn", "add", "--name", "bad", "--dsn", "mysql://root:pw@h:3306/db"])
    assert rc == 3
    assert "密码" in capsys.readouterr().out