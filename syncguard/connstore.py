r"""连接档案：只存非密码字段。

两条硬规矩（按用户要求）：
  1. 密码**永不落盘**：档案里出现带密码的 DSN 会被直接拒绝；连接时由使用者当场输入。
  2. 真实连接放**仓库外**：默认 `SYNCGUARD_HOME`（没设时：已有的 D:\GitHub\sync-guard-data 优先，否则用用户主目录下的 sync-guard-data）；
     仓库内的 connections.yaml 只放 demo 连接，可以公开。

档案格式（YAML）：

    connections:
      - name: demo_pg
        dsn: postgresql://syncguard@127.0.0.1:5432/syncguard_dst
        note: 本机 PG 演示库
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import quote, urlsplit, urlunsplit

import yaml

from syncguard import dialect as dg

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_FILE = os.path.join(REPO_ROOT, "connections.yaml")

# 仓库内档案的固定注释头：即使被程序重写也保留（v0.7.1 删一次连接把头也删了）。
REPO_HEADER = (
    "# 仓库内的连接档案：只放 demo，可以公开。\n"
    "# 真实连接请用 `syncguard conn add --store local`，落在仓库外（SYNCGUARD_HOME）。\n"
    "# 这里永远不写密码：连接时当场输入。\n"
)


class ConnError(RuntimeError):
    pass


DEFAULT_PORTS = {"postgres": 5432, "mysql": 3306}


@dataclass
class Profile:
    name: str
    dsn: str
    note: str = ""
    store: str = "local"
    db_type: str = ""
    host: str = ""
    port: int | None = None
    database: str = ""
    username: str = ""
    # v3.0.3：仅管理员可见（「测试库」）—— /api/v1/connections 对非 admin 角色不返回它，
    # 非 admin 也拿不到它的字段 / 测试连接；别人看到的就只剩实际部署用的连接。
    admin_only: bool = False

    @property
    def dialect(self) -> dg.Dialect:
        return dg.detect(self.dsn)


def build_dsn(db_type: str, host: str, port: int | None, database: str, username: str) -> str:
    """把 Navicat 式的表单字段拼成 DSN（永不含密码）。"""
    d = dg.BY_NAME.get(db_type)
    if not d:
        raise ConnError(f"不支持的连接类型：{db_type}")
    if not host:
        raise ConnError("主机不能为空")
    p = int(port or DEFAULT_PORTS.get(db_type, 0))
    if not p:
        raise ConnError(f"{d.display} 需要指定端口")
    user = quote(username or "", safe="")
    scheme = "postgresql" if db_type == "postgres" else db_type
    return f"{scheme}://{user}@{host}:{p}/{(database or '').lstrip('/')}"


# 老版本写死的默认目录：本机已有数据时继续用它（不改动已有数据）
LEGACY_HOME = r"D:\GitHub\sync-guard-data"
# 别人的机器：有 D 盘就放 D 盘（不占 C 盘），目录不存在会自动建
DRIVE_HOME = r"D:\sync-guard-data"


def _drive_home_available() -> bool:
    """Windows 上有没有 D 盘（没设 SYNCGUARD_HOME 时，有 D 盘就不用 C 盘主目录）。"""
    drive = os.path.splitdrive(DRIVE_HOME)[0]
    return bool(drive) and os.path.isdir(drive + os.sep)


def home_dir() -> str:
    r"""``SYNCGUARD_HOME``：连接档案 / 用户 / 作业 / 规则表 … 的存放目录（仓库外）。

    优先级：
      1. 环境变量 ``SYNCGUARD_HOME``（设了就用它）
      2. 老默认 ``D:\GitHub\sync-guard-data``（**存在才用** —— 本机已有数据时不动它）
      3. 有 D 盘 → ``D:\sync-guard-data``（别人 clone 下来，别占 C 盘）
      4. 没有 D 盘（或 Mac/Linux）→ ``~/sync-guard-data``
    """
    env = os.environ.get("SYNCGUARD_HOME")
    if env:
        return env
    if os.path.isdir(LEGACY_HOME):
        return LEGACY_HOME
    if _drive_home_available():
        return DRIVE_HOME
    return os.path.join(os.path.expanduser("~"), "sync-guard-data")


def store_path(store: str = "local") -> str:
    if store == "repo":
        return REPO_FILE
    if store == "local":
        return os.path.join(home_dir(), "connections.yaml")
    raise ConnError(f"未知的 store：{store}（只能是 local 或 repo）")


def _read(path: str) -> list[Profile]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    out = []
    for i, it in enumerate(raw.get("connections") or []):
        if not isinstance(it, dict) or not it.get("name") or not (it.get("dsn") or it.get("type")):
            raise ConnError(f"{path} 第 {i + 1} 条连接缺少 name，且 dsn 与 type 都没有")
        store = "repo" if path == REPO_FILE else "local"
        db_type = (it.get("type") or "").strip()
        dsn = it.get("dsn") or ""
        if not dsn and db_type:
            dsn = build_dsn(db_type, it.get("host") or "", it.get("port"),
                            it.get("database") or "", it.get("username") or "")
        out.append(Profile(name=it["name"], dsn=dsn, note=it.get("note") or "",
                           store=store, db_type=db_type, host=it.get("host") or "",
                           port=it.get("port"), database=it.get("database") or "",
                           username=it.get("username") or "",
                           admin_only=bool(it.get("admin_only"))))
    return out


def _write(path: str, profiles: list[Profile]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    items = []
    for p in profiles:
        if p.db_type:
            item = {"name": p.name, "type": p.db_type, "host": p.host,
                    "port": p.port, "database": p.database,
                    "username": p.username, "note": p.note}
        else:
            item = {"name": p.name, "dsn": p.dsn, "note": p.note}
        if getattr(p, "admin_only", False):
            item["admin_only"] = True
        items.append(item)
    data = {"connections": items}
    body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    with open(path, "w", encoding="utf-8") as f:
        if path == REPO_FILE:
            f.write(REPO_HEADER)
        f.write(body)


def assert_no_password(dsn: str) -> None:
    """档案里不允许出现密码 —— 这是"密码不落盘"的兜底。"""
    if urlsplit(dsn).password is not None:
        raise ConnError(
            "connection 的 DSN 里不能带密码（会被写进文件）。"
            "请写成 postgresql://user@host:5432/db，密码在连接时输入。")


def add(name: str, dsn: str, note: str = "", store: str = "local",
        overwrite: bool = False, admin_only: bool = False) -> Profile:
    assert_no_password(dsn)
    dg.detect(dsn)                      # 协议不认识就提前失败
    path = store_path(store)
    profiles = _read(path)
    if any(p.name == name for p in profiles):
        if not overwrite:
            raise ConnError(f"连接 {name} 已存在（加 --force 覆盖）")
        profiles = [p for p in profiles if p.name != name]
    p = Profile(name=name, dsn=dsn, note=note, store=store, admin_only=admin_only)
    profiles.append(p)
    _write(path, profiles)
    return p


def add_from_fields(name: str, db_type: str, host: str, port, database: str,
                    username: str, note: str = "", store: str = "local",
                    overwrite: bool = False, admin_only: bool = False) -> Profile:
    dsn = build_dsn(db_type, host, port, database, username)
    assert_no_password(dsn)
    path = store_path(store)
    profiles = _read(path)
    if any(p.name == name for p in profiles):
        if not overwrite:
            raise ConnError(f"连接 {name} 已存在（加 --force 覆盖）")
        profiles = [p for p in profiles if p.name != name]
    p = Profile(name=name, dsn=dsn, note=note, store=store, db_type=db_type,
                host=host, port=int(port or DEFAULT_PORTS.get(db_type, 0)),
                database=database, username=username, admin_only=admin_only)
    profiles.append(p)
    _write(path, profiles)
    return p

def remove(name: str, store: str | None = None) -> Profile:
    """删除连接档案。仓库内（repo）档案只读，只能手工编辑 connections.yaml。"""
    stores = [store] if store else ["local", "repo"]
    for s in stores:
        path = store_path(s)
        profiles = _read(path)
        hit = [p for p in profiles if p.name == name]
        if hit:
            if s == "repo" or hit[0].store == "repo":
                raise ConnError(
                    f"连接 {name} 在仓库内档案（store=repo），只读；"
                    "要删请手工编辑 connections.yaml")
            _write(path, [p for p in profiles if p.name != name])
            return hit[0]
    raise ConnError(f"找不到连接：{name}")


def all_profiles() -> list[Profile]:
    """local 优先、repo 兜底：同名的以 local 为准。"""
    merged: dict[str, Profile] = {}
    for p in _read(REPO_FILE):
        merged[p.name] = p
    for p in _read(store_path("local")):
        merged[p.name] = p
    return list(merged.values())


def find(name: str) -> Profile:
    for p in all_profiles():
        if p.name == name:
            return p
    raise ConnError(f"找不到连接：{name}（用 conn list 查看）")


def with_password(dsn: str, password: str) -> str:
    """把用户当场输入的密码临时拼进 DSN；只在内存里，不写文件、不打印。"""
    u = urlsplit(dsn)
    if not u.username:
        raise ConnError("DSN 里缺少用户名，无法注入密码")
    userinfo = f"{quote(u.username, safe='')}:{quote(password, safe='')}"
    host = u.hostname or ""
    netloc = f"{userinfo}@{host}" + (f":{u.port}" if u.port else "")
    return urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment))
