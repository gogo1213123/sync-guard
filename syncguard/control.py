"""控制面：批次登记、分片状态机、审计日志、对账结果。

状态机：
  batch: pending -> running -> committed | failed | rolled_back
  shard: pending -> running -> data_committed -> committed | failed
关键点：data_committed 与 committed 是两个事务。
数据已落库但检查点未提交 = 崩溃后的"未知状态分片"，这正是恢复逻辑要处理的。
"""
from __future__ import annotations

import datetime as _dt
import json
import uuid

from syncguard import dbprobe
from syncguard.db import Db
from syncguard.schema import CONTROL_DDL


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_batch_id() -> str:
    return "B" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:4]


def ensure_control(db: Db) -> None:
    """补建控制表：先探一遍（已存在就跳过）；缺表又没建表权限 → DdlPermissionError 写清属主 / 该授什么权。"""
    dbprobe.raise_if_denied(dbprobe.apply_ddl(db, CONTROL_DDL))
    ensure_batch_owner_column(db)      # v4.0.0：老库的控制表补 owner 列


def has_batch_owner_column(db: Db) -> bool:
    """v4.0.0：ctl_batch 有没有 owner 列（升级前建的老控制表没有）。"""
    return bool(db.scalar(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'ctl_batch' "
        "AND column_name = 'owner'"))


def ensure_batch_owner_column(db: Db) -> None:
    """v4.0.0：老库的 ctl_batch 补 owner 列（升级前没有账号隔离，老批次 owner 留空）。"""
    if has_batch_owner_column(db):
        return
    try:
        db.execute("ALTER TABLE ctl_batch ADD COLUMN IF NOT EXISTS owner TEXT")
    except Exception as e:
        if getattr(e, "pgcode", None) == "42501":
            raise dbprobe.DdlPermissionError(
                "给控制表 ctl_batch 补列 owner 失败：当前账号不是它的属主。\n"
                "  让属主执行：ALTER TABLE ctl_batch ADD COLUMN IF NOT EXISTS owner TEXT;") from None
        raise


def audit(db: Db, batch_id: str | None, event: str, detail: str = "") -> None:
    db.execute(
        "INSERT INTO ctl_audit(event_id, ts, batch_id, event, detail) VALUES (?,?,?,?,?)",
        (uuid.uuid4().hex, now(), batch_id, event, detail),
    )


def create_batch(db: Db, job: str, shards: list[dict], params: dict,
                 owner: str | None = None) -> str:
    """建批次。v4.0.0：owner = 账号（ctl_batch.owner）；不传（CLI / 旧调用）记 NULL。"""
    batch_id = new_batch_id()
    with db.transaction():
        db.execute(
            "INSERT INTO ctl_batch(batch_id, job, status, started_at, total_shards, params, owner) "
            "VALUES (?,?,?,?,?,?,?)",
            (batch_id, job, "running", now(), len(shards),
             json.dumps(params, ensure_ascii=False), owner or None),
        )
        for s in shards:
            db.execute(
                "INSERT INTO ctl_shard(batch_id, shard_no, lo, hi, status) VALUES (?,?,?,?,?)",
                (batch_id, s["shard_no"], s["lo"], s["hi"], "pending"),
            )
    audit(db, batch_id, "BATCH_CREATED", f"shards={len(shards)}")
    return batch_id


def get_batch(db: Db, batch_id: str):
    return db.one("SELECT * FROM ctl_batch WHERE batch_id=?", (batch_id,))


def latest_batch(db: Db, job: str, owner: str | None = None):
    """最近一个批次。v4.0.0：传 owner 就只看这个账号的（账号之间同名作业互不串）。"""
    if owner:
        return db.one(
            "SELECT * FROM ctl_batch WHERE job=? AND owner=? ORDER BY started_at DESC LIMIT 1",
            (job, owner))
    return db.one("SELECT * FROM ctl_batch WHERE job=? ORDER BY started_at DESC LIMIT 1", (job,))

def last_committed_rows(db: Db, job: str, owner: str | None = None) -> int | None:
    """上一批成功批次实际读了多少行（v2.0.1，用于「源端大幅缩水」熔断）。

    没有历史批次时返回 None（首跑不参与跌幅比较）。v4.0.0：传 owner 就只看这个账号的批次。
    """
    sql = "SELECT batch_id FROM ctl_batch WHERE job=? AND status='committed'"
    args: list = [job]
    if owner:
        sql += " AND owner=?"
        args.append(owner)
    row = db.one(sql + " ORDER BY started_at DESC LIMIT 1", tuple(args))
    if not row:
        return None
    return db.scalar(
        "SELECT COALESCE(SUM(rows_read),0) FROM ctl_shard WHERE batch_id=?",
        (row["batch_id"],)) or 0


def set_batch_status(db: Db, batch_id: str, status: str, note: str | None = None) -> None:
    fin = now() if status in ("committed", "failed", "rolled_back") else None
    db.execute(
        "UPDATE ctl_batch SET status=?, finished_at=COALESCE(?, finished_at), note=COALESCE(?, note) "
        "WHERE batch_id=?",
        (status, fin, note, batch_id),
    )


def list_shards(db: Db, batch_id: str) -> list[dict]:
    return db.rows(
        "SELECT * FROM ctl_shard WHERE batch_id=? ORDER BY shard_no", (batch_id,)
    )


def shard_begin(db: Db, batch_id: str, shard_no: int) -> None:
    with db.transaction():
        db.execute(
            "UPDATE ctl_shard SET status='running', started_at=? WHERE batch_id=? AND shard_no=?",
            (now(), batch_id, shard_no),
        )


def shard_data_committed(db: Db, batch_id: str, shard_no: int, rows_read: int, rows_written: int) -> None:
    """数据事务提交后立即写入的中间态。与下一个事务之间是崩溃窗口。"""
    with db.transaction():
        db.execute(
            "UPDATE ctl_shard SET status='data_committed', rows_read=?, rows_written=?, data_at=? "
            "WHERE batch_id=? AND shard_no=?",
            (rows_read, rows_written, now(), batch_id, shard_no),
        )


def shard_checkpoint(db: Db, batch_id: str, shard_no: int, elapsed_ms: int | None = None) -> None:
    with db.transaction():
        db.execute(
            "UPDATE ctl_shard SET status='committed', finished_at=?, elapsed_ms=? "
            "WHERE batch_id=? AND shard_no=?",
            (now(), elapsed_ms, batch_id, shard_no),
        )


def shard_fail(db: Db, batch_id: str, shard_no: int, error: str) -> None:
    db.execute(
        "UPDATE ctl_shard SET status='failed', error=?, finished_at=? WHERE batch_id=? AND shard_no=?",
        (error[:2000], now(), batch_id, shard_no),
    )


def mark_failed(db: Db, batch_id: str, reason: str) -> None:
    """把批次及其未完成分片标记为 failed，并写审计。

    用于运行异常、或进程中断后长时间停在 running 的收尾；已 committed / rolled_back 的批次不动。
    """
    ts = now()
    db.execute(
        "UPDATE ctl_batch SET status='failed', finished_at=COALESCE(finished_at, ?), "
        "note=COALESCE(NULLIF(note, ''), ?) WHERE batch_id=? AND status IN ('running','pending')",
        (ts, reason[:500], batch_id),
    )
    db.execute(
        "UPDATE ctl_shard SET status='failed', error=COALESCE(NULLIF(error, ''), ?), "
        "finished_at=COALESCE(finished_at, ?) "
        "WHERE batch_id=? AND status IN ('pending','running','data_committed')",
        (reason[:2000], ts, batch_id),
    )
    audit(db, batch_id, "BATCH_FAILED", reason[:2000])


def reset_shards_for_resume(db: Db, batch_id: str) -> int:
    """把未完成的分片重置为 pending。父进程在恢复批次前调用一次，避免多进程互相干扰。"""
    with db.transaction():
        n = db.scalar(
            "SELECT COUNT(*) FROM ctl_shard WHERE batch_id=? "
            "AND status IN ('running','data_committed','failed')", (batch_id,)) or 0
        if n:
            db.execute(
                "UPDATE ctl_shard SET status='pending', worker=NULL, started_at=NULL, "
                "data_at=NULL, error=NULL WHERE batch_id=? "
                "AND status IN ('running','data_committed','failed')", (batch_id,))
    if n:
        audit(db, batch_id, "SHARDS_RESET", f"count={n}")
    return n


def claim_shard(db: Db, batch_id: str, worker: str) -> dict | None:
    """原子抢占一个 pending 分片。

    PostgreSQL：SELECT ... FOR UPDATE SKIP LOCKED，多进程互不阻塞也不会抢到同一个分片。
    """
    with db.transaction():
        row = db.one(
            "SELECT shard_no FROM ctl_shard WHERE batch_id=? AND status='pending' "
            "ORDER BY shard_no LIMIT 1 FOR UPDATE SKIP LOCKED", (batch_id,))
        if not row:
            return None
        no = row["shard_no"]
        # v2.0.1：选行和改状态合成一条 UPDATE ... RETURNING。
        # 原写法在同一事务里 SELECT → UPDATE → 再 SELECT，`AND status='pending'`
        # 起不到二次校验作用（rowcount 被丢掉），并发保护全靠 FOR UPDATE SKIP LOCKED。
        return db.one(
            "UPDATE ctl_shard SET status='running', worker=?, started_at=? "
            "WHERE batch_id=? AND shard_no=? AND status='pending' RETURNING *",
            (worker, now(), batch_id, no),
        )

def shard_summary(db: Db, batch_id: str) -> dict:
    rows = db.rows(
        "SELECT status, COUNT(*) AS n, COALESCE(SUM(rows_written),0) AS w "
        "FROM ctl_shard WHERE batch_id=? GROUP BY status",
        (batch_id,),
    )
    out = {"total": 0, "rows_written": 0}
    for r in rows:
        out[r["status"]] = r["n"]
        out["total"] += r["n"]
        out["rows_written"] += r["w"]
    return out


def save_recon(db: Db, batch_id: str, layers: list[dict]) -> None:
    with db.transaction():
        for layer in layers:
            db.execute("DELETE FROM ctl_recon WHERE batch_id=? AND layer=?", (batch_id, layer["layer"]))
            db.execute(
                "INSERT INTO ctl_recon(batch_id, layer, status, detail, checked_at) VALUES (?,?,?,?,?)",
                (batch_id, layer["layer"], layer["status"],
                 json.dumps(layer.get("detail", {}), ensure_ascii=False, default=str), now()),
            )


def read_audit(db: Db, batch_id: str | None = None, limit: int = 50) -> list[dict]:
    if batch_id:
        return db.rows(
            "SELECT * FROM ctl_audit WHERE batch_id=? ORDER BY ts DESC LIMIT ?", (batch_id, limit)
        )
    return db.rows("SELECT * FROM ctl_audit ORDER BY ts DESC LIMIT ?", (limit,))
def save_quality(db: Db, batch_id: str, results: list[dict]) -> None:
    with db.transaction():
        for r in results:
            db.execute("DELETE FROM ctl_quality WHERE batch_id=? AND rule_id=?",
                       (batch_id, r["rule_id"]))
            detail = {"type": r["type"], "desc": r["desc"], "severity": r["severity"]}
            detail.update(r["detail"])
            db.execute(
                "INSERT INTO ctl_quality(batch_id, rule_id, status, checked_rows, failed_rows, detail, checked_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (batch_id, r["rule_id"], r["status"], r["checked_rows"], r["failed_rows"],
                 json.dumps(detail, ensure_ascii=False, default=str), now()),
            )