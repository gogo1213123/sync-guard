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
    # 仓库里本来就有 demo_pg_src（store=repo）
    assert cs.find("demo_pg_src").store == "repo"
    cs.add("demo_pg_src", "postgresql://u@h:5432/other", overwrite=True)
    hit = cs.find("demo_pg_src")
    assert hit.store == "local"
    assert hit.dsn.endswith("/other")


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
    assert "pg_json" in names and "demo_pg_src" in names
    assert all("password" not in d for d in data)


def test_cli_conn_add_rejects_password(store_home, capsys):
    rc = cli.main(["conn", "add", "--name", "bad", "--dsn", "mysql://root:pw@h:3306/db"])
    assert rc == 3
    assert "密码" in capsys.readouterr().out


def _fake_repo(monkeypatch):
    """把 REPO_FILE 指到临时目录，测试时不动真正的仓库文件。"""
    from syncguard import connstore as mod
    d = os.path.join(TMP, uuid.uuid4().hex[:8])
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "connections.yaml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(mod.REPO_HEADER + "connections:\n  - name: demo_x\n    dsn: postgresql://u@127.0.0.1:5432/x\n")
    monkeypatch.setattr(mod, "REPO_FILE", path)
    return path, d


def test_remove_repo_profile_refused(store_home, monkeypatch):
    """仓库内 demo 档案只读：conn rm 不能删它（v0.7.2 事故回归）。"""
    path, d = _fake_repo(monkeypatch)
    try:
        before = open(path, encoding="utf-8").read()
        with pytest.raises(cs.ConnError) as e:
            cs.remove("demo_x")
        assert "只读" in str(e.value)
        assert open(path, encoding="utf-8").read() == before
        assert cs.find("demo_x").store == "repo"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_repo_write_keeps_header(store_home, monkeypatch):
    """往仓库内新增 demo 时，文件开头的注释头要保留。"""
    path, d = _fake_repo(monkeypatch)
    try:
        cs.add("demo_y", "postgresql://u@127.0.0.1:5432/y", store="repo")
        text = open(path, encoding="utf-8").read()
        assert text.startswith(cs.REPO_HEADER)
        assert "demo_x" in text and "demo_y" in text
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_home_dir_fallback(monkeypatch, tmp_path):
    r"""SYNCGUARD_HOME 没设：老默认（存在才用）→ 有 D 盘用 D:\sync-guard-data → 没 D 盘用 ~/sync-guard-data；环境变量最优先。"""
    monkeypatch.delenv("SYNCGUARD_HOME", raising=False)
    legacy = tmp_path / "legacy_home"
    monkeypatch.setattr(cs, "LEGACY_HOME", str(legacy))
    monkeypatch.setattr(cs, "DRIVE_HOME", str(tmp_path / "drive_home"))

    # 1) 老目录不存在、也没有 D 盘 → 用户主目录
    monkeypatch.setattr(cs, "_drive_home_available", lambda: False)
    assert cs.home_dir() == os.path.join(os.path.expanduser("~"), "sync-guard-data")

    # 2) 有 D 盘 → D:\sync-guard-data（不占 C 盘）
    monkeypatch.setattr(cs, "_drive_home_available", lambda: True)
    assert cs.home_dir() == str(tmp_path / "drive_home")

    # 3) 老目录存在 → 沿用（本机已有数据不动），即使有 D 盘
    legacy.mkdir()
    assert cs.home_dir() == str(legacy)

    # 4) 环境变量最优先
    monkeypatch.setenv("SYNCGUARD_HOME", str(tmp_path / "env_home"))
    assert cs.home_dir() == str(tmp_path / "env_home")
