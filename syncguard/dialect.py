"""SQL 方言判定与能力声明。

两层判定：
  1) 声明层 detect(dsn)：从 DSN 的 scheme 推断，不连库，永远可用；
  2) 探测层 probe(dsn)：连上后查服务端版本，确认"声明的方言"没有撒谎
     （mysql:// 连到 MariaDB、postgresql:// 连到 Greenplum 都属于这种情况）。

约定：业务代码只问 dialect.supports("能力")，不再写 `if backend == "postgres"`。
新增一种库 = 新增一个 Dialect 实例 + 一组测试，不改引擎。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit


class DialectError(RuntimeError):
    pass


@dataclass(frozen=True)
class Dialect:
    name: str
    display: str
    schemes: tuple[str, ...]
    placeholder: str
    quote: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    driver: str | None = None            # None = Python 内置

    def supports(self, cap: str) -> bool:
        return cap in self.capabilities


# 能力清单（用字符串而不是枚举，方便在输出里直接打印）
SQLITE = Dialect(
    name="sqlite", display="SQLite", schemes=("sqlite",),
    placeholder="?", quote='"', driver=None,
    capabilities=frozenset({"on_conflict", "insert_or_ignore", "executemany_bulk",
                            "named_cursor_unsupported", "comments_unsupported"}),
)

POSTGRES = Dialect(
    name="postgres", display="PostgreSQL", schemes=("postgres", "postgresql"),
    placeholder="%s", quote='"', driver="psycopg2",
    capabilities=frozenset({"on_conflict", "excluded_inserted", "named_cursor",
                            "skip_locked", "comment_on", "timestamptz",
                            "execute_values_bulk", "collate_c"}),
)

MYSQL = Dialect(
    name="mysql", display="MySQL", schemes=("mysql", "mariadb"),
    placeholder="%s", quote="`", driver="pymysql",
    capabilities=frozenset({"on_duplicate_key", "values_inserted", "skip_locked",
                            "datetime_no_tz", "table_comment", "executemany_bulk",
                            "server_side_cursor"}),
)

ALL: tuple[Dialect, ...] = (SQLITE, POSTGRES, MYSQL)
BY_NAME = {d.name: d for d in ALL}


def detect(dsn: str) -> Dialect:
    """声明层：只看 scheme，不连库。认不出就报错并列出支持列表。"""
    try:
        scheme = urlsplit(dsn).scheme.lower()
    except ValueError as e:
        raise DialectError(f"DSN 格式无法解析：{e}") from e
    if not scheme:
        raise DialectError("DSN 缺少 scheme，形如 postgresql://user:pass@host:5432/db")
    for d in ALL:
        if scheme in d.schemes:
            return d
    supported = sorted({s for d in ALL for s in d.schemes})
    raise DialectError(f"不支持的 DSN 协议 '{scheme}'；目前支持：{', '.join(supported)}")


_CRED_RE = re.compile(r"(://[^:/@]+):[^@/]*@")


def mask_dsn(dsn: str) -> str:
    """把 DSN 里的密码替换成 ***，用于日志和命令行输出。"""
    if not dsn:
        return dsn
    return _CRED_RE.sub(r"\1:***@", dsn)


def decode_driver_error(exc: BaseException) -> str | None:
    """把驱动的乱码异常翻成人话。

    Windows 中文版 PostgreSQL 的报错信息是 GBK 字节，psycopg2 按 UTF-8 解码会抛
    UnicodeDecodeError（"'utf-8' codec can't decode byte 0xd6"）。
    这里回退到 GBK 还原原文；不是这种情况返回 None。
    """
    if not isinstance(exc, UnicodeDecodeError):
        return None
    raw = bytes(exc.object) if isinstance(exc.object, (bytes, bytearray)) else b""
    for enc in ("gbk", "cp936"):
        try:
            text = raw.decode(enc).strip()
            if text:
                return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace").strip() or None


def family_of(raw_version: str | None) -> str | None:
    """从服务端版本串猜它属于哪一族，用于核对声明是否属实。"""
    s = (raw_version or "").lower()
    if "mariadb" in s:
        return "mariadb"
    if "mysql" in s:
        return "mysql"
    if "postgresql" in s or "postgres" in s:
        return "postgres"
    if "sqlite" in s:
        return "sqlite"
    return None


def _match(declared: Dialect, family: str | None) -> bool:
    if family is None:
        return True                       # 版本串认不出，不判为不一致
    if declared.name == "mysql" and family in ("mysql", "mariadb"):
        return True                       # MariaDB 走 MySQL 方言
    return declared.name == family


def probe(dsn: str) -> dict:
    """探测层：连库取版本。失败抛 DialectError（含"缺哪个驱动"这类可执行信息）。"""
    d = detect(dsn)

    if d.name == "sqlite":
        import sqlite3
        conn = sqlite3.connect(":memory:")      # 不落文件，只读库版本
        try:
            raw = conn.execute("select sqlite_version()").fetchone()[0]
        finally:
            conn.close()

    elif d.name == "postgres":
        try:
            import psycopg2
        except ImportError as e:
            raise DialectError("缺少驱动 psycopg2：pip install psycopg2-binary") from e
        try:
            conn = psycopg2.connect(dsn)
        except Exception as e:
            raise DialectError(f"连接失败：{decode_driver_error(e) or e}") from None
        try:
            with conn.cursor() as cur:
                cur.execute("select version()")
                raw = cur.fetchone()[0]
        finally:
            conn.close()

    elif d.name == "mysql":
        try:
            import pymysql
        except ImportError as e:
            raise DialectError("缺少驱动 pymysql：pip install pymysql") from e
        u = urlsplit(dsn)
        try:
            conn = pymysql.connect(
                host=u.hostname or "127.0.0.1", port=u.port or 3306,
                user=unquote(u.username or ""), password=unquote(u.password or ""),
                database=(u.path or "/").lstrip("/") or None, connect_timeout=5,
            )
        except Exception as e:
            raise DialectError(f"连接失败：{decode_driver_error(e) or e}") from None
        try:
            with conn.cursor() as cur:
                cur.execute("select version()")
                raw = cur.fetchone()[0]
        finally:
            conn.close()

    else:                                  # 理论上不会走到
        raise DialectError(f"未实现探测：{d.name}")

    fam = family_of(raw)
    return {
        "declared": d.name,
        "display": d.display,
        "server_version": raw,
        "family": fam,
        "match": _match(d, fam),
        "capabilities": sorted(d.capabilities),
    }
