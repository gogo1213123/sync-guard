"""执行引擎：分片循环 + 两个事务的提交点 + 崩溃恢复。

每个分片的执行序列（commit.mode=per_shard）：
    T1  BEGIN .. UPDATE ctl_shard=status:running .. COMMIT
    T2  BEGIN .. 写入本分片数据 .. COMMIT            <-- 数据已提交
        （崩溃窗口：此刻已落库，但检查点还没写）
    T3  BEGIN .. UPDATE ctl_shard=status:data_committed .. COMMIT
    T4  BEGIN .. UPDATE ctl_shard=status:committed .. COMMIT

恢复规则：
    insert 模式：按 (_batch_id, _shard_no) 删除残行，再重写（因为追加写不幂等）
    upsert 模式：直接重写，落库结果相同（幂等），无需删除
"""
from __future__ import annotations

import datetime as _dt
import json
import os

from syncguard import control, standards
from syncguard.config import JobConfig
from syncguard.db import Db
from syncguard.extract import iter_rows, plan_shards
from syncguard.load import build_writer, row_hash
from syncguard.schema import (apply_comments, source_comment_map, source_ddl,
                               target_comment_map, target_ddl)


class EmptySource(RuntimeError):
    pass


class InjectedCrash(RuntimeError):
    pass


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def init_all(cfg: JobConfig, force: bool = False) -> None:
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    if force:
        src.execute(f"DROP TABLE IF EXISTS {cfg.source_table}")
        # 标准化视图依赖目标表，必须先删视图，否则 DROP TABLE 会被依赖挡住
        tgt.execute(f"DROP VIEW IF EXISTS {standards.STD_VIEW}")
        tgt.execute(f"DROP TABLE IF EXISTS {cfg.target_table}")
        for t in ("ctl_batch", "ctl_shard", "ctl_audit", "ctl_recon", "ctl_before_image"):
            tgt.execute(f"DROP TABLE IF EXISTS {t}")
    for stmt in source_ddl(cfg.source_table):
        src.execute(stmt)
    for stmt in target_ddl(cfg):
        tgt.execute(stmt)
    control.ensure_control(tgt)
    apply_comments(src, source_comment_map(cfg))
    apply_comments(tgt, target_comment_map(cfg))
    # 码表建过就顺手把标准视图重建出来（没建过就跳过，等 std 命令再建）
    if standards.has_standards(tgt):
        standards.ensure_std_view(tgt, cfg.target_table, cfg.tech_columns)
    src.close()
    tgt.close()


def run(cfg: JobConfig, batch_id: str | None = None, fault: str | None = None,
        fault_shard: int = 0, log=print, page_hook=None) -> dict:
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    control.ensure_control(tgt)
    writer = build_writer(cfg)
    stats = {"batch_id": None, "read": 0, "written": 0, "skipped_shards": 0,
             "recovered_rows": 0, "shards": 0}

    if batch_id:
        batch = control.get_batch(tgt, batch_id)
        if not batch:
            raise RuntimeError(f"批次不存在：{batch_id}")
        if batch["status"] == "committed":
            log(f"[resume] 批次 {batch_id} 已提交，无需重跑")
            stats["batch_id"] = batch_id
            return stats
        control.set_batch_status(tgt, batch_id, "running")
        control.audit(tgt, batch_id, "BATCH_RESUMED")
        log(f"[resume] 继续批次 {batch_id}")
    else:
        shards = plan_shards(src, cfg)
        if not shards:
            control.audit(tgt, None, "SOURCE_EMPTY", cfg.source_table)
            if cfg.empty_source == "abort":
                raise EmptySource(
                    f"源表 {cfg.source_table} 为空（或分片列为空），按配置熔断，未写入任何数据"
                )
        batch_id = control.create_batch(
            tgt, cfg.name, shards,
            {"shard_size": cfg.shard_size, "page_size": cfg.page_size,
             "page_mode": cfg.page_mode, "write_mode": cfg.write_mode,
             "commit_mode": cfg.commit_mode, "tech_columns": cfg.tech_columns},
        )
        log(f"[batch] {batch_id}  分片数={len(shards)}")

    stats["batch_id"] = batch_id
    shards = control.list_shards(tgt, batch_id)
    stats["shards"] = len(shards)

    if cfg.commit_mode == "single":
        # 单事务：整个过程只有一次提交。崩溃 = 全部回滚，且没有分片进度可查。
        total = 0
        with tgt.transaction():
            for sh in shards:
                n = _process_single(src, tgt, cfg, writer, sh, page_hook)
                total += n
                if fault and fault_shard == sh["shard_no"]:
                    _inject(fault, batch_id, sh["shard_no"], log, rows=total)
        with tgt.transaction():
            for sh in shards:
                tgt.execute("UPDATE ctl_shard SET status='committed', rows_read=rows_written, finished_at=? "
                            "WHERE batch_id=? AND shard_no=?", (utc_now(), batch_id, sh["shard_no"]))
        stats["written"] = total
        stats["read"] = total
        control.set_batch_status(tgt, batch_id, "committed")
        control.audit(tgt, batch_id, "BATCH_COMMITTED", f"rows={total} single_txn")
        log(f"[done] 单事务提交，共写入 {total} 行")
        return stats

    for sh in shards:
        no = sh["shard_no"]
        if sh["status"] == "committed":
            stats["skipped_shards"] += 1
            continue
        if sh["status"] in ("running", "data_committed", "failed"):
            rec = _recover_residual(cfg, tgt, batch_id, no)
            stats["recovered_rows"] += rec
            if rec:
                log(f"[recover] 分片 {no} 发现上次崩溃残留 {rec} 行，已按批次+分片清理")
        control.shard_begin(tgt, batch_id, no)

        read, written = 0, 0
        with tgt.transaction():
            for page in iter_rows(src, cfg, sh, on_page=page_hook):
                written += writer(tgt, page, batch_id, no, utc_now())
                read += len(page)

        if fault and fault_shard == no:
            _inject(fault, batch_id, no, log, rows=written)

        control.shard_data_committed(tgt, batch_id, no, read, written)
        control.shard_checkpoint(tgt, batch_id, no)
        stats["read"] += read
        stats["written"] += written
        log(f"[shard {no}/{len(shards)}] 读 {read} 写 {written} 已提交")

    control.set_batch_status(tgt, batch_id, "committed")
    control.audit(tgt, batch_id, "BATCH_COMMITTED", f"rows={stats['written']}")
    log(f"[done] 批次 {batch_id} 提交完成，共写入 {stats['written']} 行")
    return stats


def _process_single(src: Db, tgt: Db, cfg: JobConfig, writer, sh: dict, page_hook) -> int:
    n = 0
    for page in iter_rows(src, cfg, sh, on_page=page_hook):
        n += writer(tgt, page, "SINGLE", sh["shard_no"], utc_now())
    return n


def _inject(fault: str, batch_id: str, shard_no: int, log, rows: int) -> None:
    log(f"[fault] 分片 {shard_no} 数据事务已提交（{rows} 行），即将在检查点前中断进程")
    if fault == "hard-exit":
        import sys
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(4)
    raise InjectedCrash(f"注入崩溃：分片 {shard_no} 数据已提交、检查点未写")


def _recover_residual(cfg: JobConfig, tgt: Db, batch_id: str, shard_no: int) -> int:
    if not cfg.tech_columns:
        return 0
    t = cfg.target_table
    n = tgt.scalar(f"SELECT COUNT(*) FROM {t} WHERE _batch_id=? AND _shard_no=?", (batch_id, shard_no))
    if not n:
        return 0
    if cfg.write_mode == "insert":
        with tgt.transaction():
            tgt.execute(f"DELETE FROM {t} WHERE _batch_id=? AND _shard_no=?", (batch_id, shard_no))
        control.audit(tgt, batch_id, "RECOVER_RESIDUAL", f"shard={shard_no} deleted={n}")
        return n
    # upsert：残行就是目标状态，重写即可，删除反而会丢数据
    control.audit(tgt, batch_id, "RECOVER_IDEMPOTENT", f"shard={shard_no} rows={n}")
    return 0


def rollback(cfg: JobConfig, batch_id: str, dry_run: bool = False) -> dict:
    """按批次回滚：删除本批写入的行，并用覆盖前镜像还原被本批覆盖的旧值。

    返回 {"deleted", "restored", "conflicts"}。
    conflicts = 该行后来又被更晚的批次覆盖过 —— 跳过，绝不破坏后来批次的数据。
    """
    if not cfg.tech_columns:
        raise RuntimeError("该作业没有批次列，无法按批次回滚（这正是要暴露的问题）")
    tgt = Db(cfg.target_dsn)
    t = cfg.target_table
    batch = control.get_batch(tgt, batch_id)
    if batch and batch["status"] == "rolled_back":
        raise RuntimeError(f"批次 {batch_id} 已经回滚过，拒绝重复回滚")

    owned = tgt.scalar(f"SELECT COUNT(*) FROM {t} WHERE _batch_id=?", (batch_id,)) or 0
    images = _load_before_images(tgt, batch_id, t)

    plan, conflicts = [], 0
    for img in images:
        key_vals = json.loads(img["key_json"])
        where = " AND ".join(f"{k}=?" for k in cfg.key)
        cur = tgt.one(f"SELECT _batch_id FROM {t} WHERE {where}", key_vals)
        if cur is None or cur["_batch_id"] == batch_id:
            plan.append(img)
        else:
            conflicts += 1

    if dry_run:
        return {"deleted": owned, "restored": len(plan), "conflicts": conflicts}

    restored = 0
    with tgt.transaction():
        if owned:
            tgt.execute(f"DELETE FROM {t} WHERE _batch_id=?", (batch_id,))
        for img in plan:
            _restore_one(tgt, cfg, img)
            restored += 1

    note = f"deleted={owned} restored={restored} conflicts={conflicts}"
    control.set_batch_status(tgt, batch_id, "rolled_back", note)
    control.audit(tgt, batch_id, "BATCH_ROLLED_BACK", note)
    return {"deleted": owned, "restored": restored, "conflicts": conflicts}


def _load_before_images(tgt: Db, batch_id: str, table: str) -> list[dict]:
    """取本批的前镜像，同一主键只保留最早一条（本批内重试可能产生重复快照）。"""
    try:
        rows = tgt.rows(
            "SELECT key_json, row_json FROM ctl_before_image "
            "WHERE batch_id=? AND table_name=? ORDER BY captured_at, shard_no",
            (batch_id, table),
        )
    except Exception:
        return []          # v0.1 的库里没有这张表：退回"只删不还原"的旧行为
    seen: dict[str, dict] = {}
    for r in rows:
        seen.setdefault(r["key_json"], r)
    return list(seen.values())


def _restore_one(tgt: Db, cfg: JobConfig, img: dict) -> None:
    row = json.loads(img["row_json"])
    # 恢复时重算指纹：JSON 往返会改变数值表示（123.40 与 123.4）
    if "_row_hash" in row:
        row["_row_hash"] = row_hash([row.get(c) for c in cfg.columns])
    cols = [c for c in cfg.target_columns if c in row]
    marks = ", ".join(["?"] * len(cols))
    tgt.execute(
        f"INSERT INTO {cfg.target_table} ({', '.join(cols)}) VALUES ({marks})",
        [row[c] for c in cols],
    )