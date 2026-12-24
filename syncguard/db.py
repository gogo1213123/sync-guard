"""极薄的数据库访问层（PostgreSQL）。

源库、目标库各一个独立连接，模拟真实跨库场景。
刻意不引入 ORM：让 keyset 分页、分片事务边界、批次回滚这些
关键动作在代码里一眼可见。
"""
from __future__ import annotations

import contextlib
from typing import Any, Sequence


class DbError(RuntimeError):
    pass


class Db:
    """一个 DSN 对应一个物理连接。源端与目标端必须是两个 Db 实例。"""

    def __init__(self, dsn: str):
        self.dsn = dsn
        if not dsn or not dsn.startswith(("postgresql://", "postgres://")):
            raise DbError("只支持 PostgreSQL DSN（形如 postgresql://user@host:5432/db）")
        import psycopg2  # 可选依赖
        from syncguard.dialect import decode_driver_error

        self.kind = "postgres"
        try:
            self.conn = psycopg2.connect(dsn)
        except Exception as e:      # 含中文 Windows 上 PG 的 GBK 报错
            raise DbError(f"PostgreSQL 连接失败：{decode_driver_error(e) or e}") from None
        # 默认自动提交，只有 transaction() 里才显式关掉。否则 DDL 会挂在隐式事务里不提交。
        self.conn.autocommit = True

    # ---------- 基础操作 ----------
    def _adapt(self, sql: str) -> str:
        return sql.replace("?", "%s")

    def execute(self, sql: str, params: Sequence[Any] = ()):
        cur = self.conn.cursor()
        q = self._adapt(sql)
        # psycopg2 只要收到第二个参数就会做 % 展开。SQL 里带字面量 %（如 ILIKE '%x%'）
        # 又传了空元组时会报 "unsupported format character"。空参数就不传。
        if params:
            cur.execute(q, tuple(params))
        else:
            cur.execute(q)
        return cur

    def executemany(self, sql: str, seq):
        cur = self.conn.cursor()
        cur.executemany(self._adapt(sql), [tuple(p) for p in seq])
        return cur

    def rows(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        cur = self.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def one(self, sql: str, params: Sequence[Any] = ()):
        r = self.rows(sql, params)
        return r[0] if r else None

    def scalar(self, sql: str, params: Sequence[Any] = ()):
        cur = self.execute(sql, params)
        row = cur.fetchone()
        return None if row is None else row[0]

    def stream(self, sql: str, params: Sequence[Any] = ()):
        """逐行游标（大表对账用，不把结果集读进内存）。

        PostgreSQL 走服务端游标（named cursor）：结果集留在服务端，客户端按 itersize 分块取，
        不会像普通游标那样把整张表的 fetchall 进内存。
        """
        yield from self._pg_stream(sql, params)

    def _pg_stream(self, sql: str, params: Sequence[Any] = (), itersize: int = 5000):
        import uuid as _uuid
        prev_autocommit = self.conn.autocommit
        self.conn.autocommit = False      # named cursor 必须活在事务里
        cur = None
        try:
            cur = self.conn.cursor(name="sg_" + _uuid.uuid4().hex[:10])
            cur.itersize = itersize
            cur.execute(self._adapt(sql), tuple(params) if params else None)
            # 服务端游标的 description 要等第一次取数之后才可用
            first = cur.fetchone()
            cols = [d[0] for d in cur.description]
            if first is not None:
                yield dict(zip(cols, first))
            for r in cur:
                yield dict(zip(cols, r))
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            try:
                self.conn.rollback()      # 只读流：结束即释放快照，不提交任何东西
            except Exception:
                pass
            self.conn.autocommit = prev_autocommit

    # ---------- 批量写 ----------
    def bulk_write(self, prefix: str, suffix: str, ncols: int, seq, page_size: int = 2000) -> int:
        """批量写入。prefix 形如 'INSERT INTO t (a,b)'，suffix 形如 'ON CONFLICT ... DO UPDATE ...'。

        PostgreSQL 用 psycopg2 的 execute_values（每 2000 行一次往返），
        比 executemany 快一个数量级。
        """
        rows = [tuple(r) for r in seq]
        if not rows:
            return 0
        from psycopg2.extras import execute_values
        cur = self.conn.cursor()
        execute_values(cur, f"{prefix} VALUES %s {suffix}".strip(), rows, page_size=page_size)
        return len(rows)

    # ---------- 事务 ----------
    @contextlib.contextmanager
    def transaction(self):
        """显式事务。"""
        self.conn.autocommit = False
        try:
            yield self
        except BaseException:
            self.conn.rollback()
            raise
        else:
            self.conn.commit()
        finally:
            self.conn.autocommit = True

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass