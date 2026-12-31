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

import contextlib
import datetime as _dt
import json
import os
import time

from syncguard import control, dbprobe, standards
from syncguard.config import JobConfig
from syncguard.db import Db
from syncguard.extract import iter_rows, plan_shards
from syncguard.load import build_writer, row_hash
from syncguard.schema import (apply_comments, ensure_first_batch_column,
                               has_first_batch_column, source_comment_map, source_ddl,
                               target_comment_map, target_ddl)


class EmptySource(RuntimeError):
    pass


class InjectedCrash(RuntimeError):
    pass


class JobBusy(RuntimeError):
    """同一作业已有批次在运行（v3.0.2 单实例锁）。"""


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def init_all(cfg: JobConfig, force: bool = False, create_source: bool = True) -> list[dict]:
    """补建缺失的源表 / 目标表 / 控制表结构（非破坏性；force=True 才 DROP 重建）。

    连库后先解析一遍（对象在不在 / 属主是谁 / 当前账号能不能建），再决定每条 DDL：
      - 已存在 → 跳过（PG 的 CREATE INDEX IF NOT EXISTS 即使索引已存在也会先查属主 → 42501）
      - 缺对象但当前账号不是属主 / 没 CREATE 权限 → 抛 DdlPermissionError，
        写清「属主是谁、让谁跑哪条 SQL」
    返回 DDL 执行记录（created / exists / denied），接口可以把「跳过了什么」带给页面。
    """
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    notes: list[dict] = []
    try:
        if force:
            if create_source:              # 映射作业的源表是既有表，绝不能删
                dbprobe.require_owner(src, cfg.source_table, "DROP")
                src.execute(f"DROP TABLE IF EXISTS {cfg.source_table}")
            # 标准化视图依赖目标表，必须先删视图，否则 DROP TABLE 会被依赖挡住
            if getattr(cfg, "mapping", None) is None:   # 视图只依赖固定业务列，映射作业别动它
                dbprobe.require_owner(tgt, standards.STD_VIEW, "DROP")
                tgt.execute(f"DROP VIEW IF EXISTS {standards.STD_VIEW}")
            dbprobe.require_owner(tgt, cfg.target_table, "DROP")
            tgt.execute(f"DROP TABLE IF EXISTS {cfg.target_table}")
            for t in ("ctl_batch", "ctl_shard", "ctl_audit", "ctl_recon", "ctl_before_image", "ctl_quality"):
                dbprobe.require_owner(tgt, t, "DROP")
                tgt.execute(f"DROP TABLE IF EXISTS {t}")
        if create_source:                  # 映射作业里源表是既有表，不能按演示结构去建
            notes += dbprobe.apply_ddl(src, source_ddl(cfg.source_table))
        notes += dbprobe.apply_ddl(tgt, target_ddl(cfg))
        if cfg.tech_columns:
            ensure_first_batch_column(tgt, cfg.target_table)   # v3.0.1：老表补 _first_batch_id + 回填
        control.ensure_control(tgt)
        dbprobe.raise_if_denied(notes)     # 缺对象又没权限 → 告诉人「属主是谁 / 让谁跑哪条 SQL」
        if create_source:
            apply_comments(src, source_comment_map(cfg))
        apply_comments(tgt, target_comment_map(cfg))
        # 码表建过就顺手把标准视图重建出来（没建过就跳过，等 std 命令再建）
        # 标准化视图是按固定业务列写的；映射目标表的列由映射定义，不能套用
        if getattr(cfg, "mapping", None) is None and standards.has_standards(tgt):
            standards.ensure_std_view(tgt, cfg.target_table, cfg.tech_columns)
    finally:
        src.close()
        tgt.close()
    return notes


def prepare_batch(cfg: JobConfig, batch_id: str | None = None, log=print) -> str:
    """建批次，或恢复已有批次。多进程时由父进程调用一次，避免 N 个子进程抢着建批次。"""
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    control.ensure_control(tgt)

    if batch_id:
        batch = control.get_batch(tgt, batch_id)
        if not batch:
            raise RuntimeError(f"批次不存在：{batch_id}")
        if batch["status"] == "committed":
            log(f"[resume] 批次 {batch_id} 已提交，无需重跑")
            return batch_id
        control.set_batch_status(tgt, batch_id, "running")
        control.audit(tgt, batch_id, "BATCH_RESUMED")
        reset = control.reset_shards_for_resume(tgt, batch_id)
        log(f"[resume] 继续批次 {batch_id}，{reset} 个未完成分片重置为 pending")
        return batch_id

    shards = plan_shards(src, cfg)
    if not shards:
        control.audit(tgt, None, "SOURCE_EMPTY", cfg.source_table)
        if cfg.empty_source == "abort":
            raise EmptySource(
                f"源表 {cfg.source_table} 为空（或分片列为空），按配置熔断，未写入任何数据"
            )
    # v2.0.1：empty_source=abort 以前只挡「源端全空」。上游只删一部分（重出数、
    # 只保留近 N 天、误删区间）时分片仍然非空，旧行就永久留在目标端当孤儿，
    # 而四层对账只看本批口径，检查全 PASS。这里加一道「行数大幅缩水」熔断。
    if cfg.empty_source == "abort" and cfg.min_rows_ratio > 0:
        prev = control.last_committed_rows(tgt, cfg.name, owner=cfg.owner or None)
        # 小表不算：演示 / 回归里 100 行降到 5 行是正常业务变更，比例跌幅没有统计意义。
        if prev and prev >= 1000:
            now_rows = src.scalar(f"SELECT COUNT(*) FROM {cfg.source_table}") or 0
            if now_rows < prev * cfg.min_rows_ratio:
                control.audit(tgt, None, "SOURCE_SHRUNK", f"prev={prev} now={now_rows}")
                raise EmptySource(
                    f"源表 {cfg.source_table} 行数从上一批 {prev} 降到 {now_rows}"
                    f"（低于阈值 {cfg.min_rows_ratio:.0%}），按 empty_source=abort 熔断。"
                    f"确属正常缩量就把 write.min_rows_ratio 调小或设 0"
                )
    bid = control.create_batch(
        tgt, cfg.name, shards,
        {"shard_size": cfg.shard_size, "page_size": cfg.page_size,
         "page_mode": cfg.page_mode, "write_mode": cfg.write_mode,
         "commit_mode": cfg.commit_mode, "tech_columns": cfg.tech_columns},
        owner=cfg.owner or None,          # v4.0.0：批次归属账号
    )
    log(f"[batch] {bid}  分片数={len(shards)}")
    return bid


def _mark_batch_failed(cfg: JobConfig, batch_id: str, exc: BaseException) -> None:
    """异常收尾：把批次和未完成分片落成 failed，避免任务失败后界面一直显示「运行中」。

    不吞异常（调用方继续 raise）；收尾自身出错也不影响原异常。
    """
    msg = f"{type(exc).__name__}: {exc}"
    try:
        tgt = Db(cfg.target_dsn)
        try:
            control.ensure_control(tgt)
            batch = control.get_batch(tgt, batch_id)
            if not batch or batch["status"] in ("committed", "rolled_back", "failed"):
                return
            control.mark_failed(tgt, batch_id, msg)
        finally:
            tgt.close()
    except Exception:
        pass


@contextlib.contextmanager
def job_lock(cfg: JobConfig):
    """整作业单实例锁（v3.0.2）：同一作业同一时间只允许一个批次在跑。

    为什么要有：分片级互斥（claim_shard 的 FOR UPDATE SKIP LOCKED）只保证「同一批次的多个 worker
    不抢同一分片」；两批同时跑同一个作业谁也拦不住 —— 会互相覆盖写同一张目标表，而对账 L3/L4 用
    全表口径，照样 PASS。这里用 PG 的会话级 advisory lock（跨进程 / 跨客户端都生效）拦一道：
    拿不到锁直接抛 JobBusy，连批次都不建。锁挂在一条独立连接上，run 结束（含异常）就释放。
    """
    tgt = Db(cfg.target_dsn)
    # v4.0.0：锁 key 带上账号 —— 不同账号的同名作业互不阻塞（各管各的工作区）
    key = f"syncguard:{cfg.owner}:{cfg.name}" if cfg.owner else f"syncguard:{cfg.name}"
    try:
        got = tgt.scalar("SELECT pg_try_advisory_lock(hashtext(?))", (key,))
    except Exception:
        tgt.close()
        raise
    if not got:
        who = ""
        try:
            if cfg.owner:
                who = tgt.scalar(
                    "SELECT batch_id FROM ctl_batch WHERE job=? AND owner=? AND status='running' "
                    "ORDER BY started_at DESC LIMIT 1", (cfg.name, cfg.owner)) or ""
            else:
                who = tgt.scalar(
                    "SELECT batch_id FROM ctl_batch WHERE job=? AND status='running' "
                    "ORDER BY started_at DESC LIMIT 1", (cfg.name,)) or ""
        except Exception:
            who = ""
        tgt.close()
        hint = f"（批次 {who}）" if who else ""
        raise JobBusy(f"同一作业已有批次在运行{hint}：{cfg.name}。等它跑完再运行，或先处理那个批次")
    try:
        yield
    finally:
        try:
            tgt.scalar("SELECT pg_advisory_unlock(hashtext(?))", (key,))
        except Exception:
            pass
        tgt.close()


def run(cfg: JobConfig, batch_id: str | None = None, fault: str | None = None,
        fault_shard: int = 0, log=print, page_hook=None, worker: str | None = None) -> dict:
    """执行同步（入口）：异常时把批次落到 failed；注入崩溃（InjectedCrash）除外 ——
    那是「进程被 kill -9」的模拟，批次保持 running 留给恢复实验。

    v3.0.2：worker=None（单进程 / 协调者）先拿整作业单实例锁（job_lock），拿不到抛 JobBusy；
    多进程的 worker 不拿锁（锁在父进程那个会话上）。
    """
    if worker is not None:
        if not batch_id:
            # 多进程：父进程已经 prepare 过；worker 若再 prepare，会把别的 worker
            # 刚抢占的 running 分片重置回 pending（并发安全 bug）
            raise RuntimeError("多进程模式必须先由父进程 prepare_batch，再传入 batch_id")
        return _run_impl(cfg, batch_id, fault=fault, fault_shard=fault_shard,
                         log=log, page_hook=page_hook, worker=worker)

    with job_lock(cfg):
        # 单进程：负责建批次 / 恢复时重置残片
        batch_id = prepare_batch(cfg, batch_id, log)
        try:
            return _run_impl(cfg, batch_id, fault=fault, fault_shard=fault_shard,
                             log=log, page_hook=page_hook, worker=worker)
        except InjectedCrash:
            raise
        except BaseException as e:  # noqa: BLE001 - 收尾后原样抛出
            _mark_batch_failed(cfg, batch_id, e)
            raise


def _run_impl(cfg: JobConfig, batch_id: str, fault: str | None = None,
              fault_shard: int = 0, log=print, page_hook=None, worker: str | None = None) -> dict:
    """执行同步主体。worker=None 走单进程顺序循环（与 v0.1 行为一致）；
    指定 worker 时循环 claim_shard 抢占分片，供多进程并发执行。"""
    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)
    control.ensure_control(tgt)
    if cfg.tech_columns:
        ensure_first_batch_column(tgt, cfg.target_table)       # v3.0.1：老表补 _first_batch_id（幂等）
    writer = build_writer(cfg)
    stats = {"batch_id": batch_id, "read": 0, "written": 0, "skipped_shards": 0,
             "recovered_rows": 0, "shards": 0, "worker": worker}

    batch = control.get_batch(tgt, batch_id)
    if batch and batch["status"] == "committed":
        stats["shards"] = len(control.list_shards(tgt, batch_id))
        return stats

    shards = control.list_shards(tgt, batch_id)
    stats["shards"] = len(shards)

    if cfg.commit_mode == "single":
        if worker:
            raise RuntimeError("commit.mode=single 不支持多进程（整批只有一个事务）")
        # v2.0.1：single 整批一个事务，崩溃后有两种残留：
        # ①事务已回滚（无行，分片 pending）；②事务已提交、检查点未写（有行，分片 running）。
        # 以前不区分②，直接开新事务重写 → 重复插入（insert）或记账为 0；
        # 现在恢复时先把本批残留行清掉再整批重来。
        cleared = _clear_batch_rows(cfg, tgt, batch_id)
        if cleared:
            log(f"[recover] 单事务批次 {batch_id} 发现上次提交残留 {cleared} 行，已清掉重跑")
        total = 0
        spent: dict[int, int] = {}
        with tgt.transaction():
            for sh in shards:
                t0 = time.perf_counter()
                n = _process_single(src, tgt, cfg, writer, sh, page_hook, batch_id)
                spent[sh["shard_no"]] = int((time.perf_counter() - t0) * 1000)
                total += n
                if fault and fault_shard == sh["shard_no"]:
                    _inject(fault, batch_id, sh["shard_no"], log, rows=total)
        with tgt.transaction():
            for sh in shards:
                tgt.execute("UPDATE ctl_shard SET status='committed', rows_read=rows_written, finished_at=?, "
                            "elapsed_ms=? WHERE batch_id=? AND shard_no=?",
                            (utc_now(), spent.get(sh["shard_no"]), batch_id, sh["shard_no"]))
        stats["written"] = total
        stats["read"] = total
        control.set_batch_status(tgt, batch_id, "committed")
        control.audit(tgt, batch_id, "BATCH_COMMITTED", f"rows={total} single_txn")
        log(f"[done] 单事务提交，共写入 {total} 行")
        return stats

    if worker is None:
        for sh in shards:
            no = sh["shard_no"]
            if sh["status"] == "committed":
                stats["skipped_shards"] += 1
                continue
            # 恢复批量时状态已被重置为 pending，所以这里不能只看"运行中"；
            # 非 committed 的分片一律先查残行（upsert 下是 no-op，insert 下会清理）
            rec = _recover_residual(cfg, tgt, batch_id, no)
            stats["recovered_rows"] += rec
            if rec:
                log(f"[recover] 分片 {no} 发现上次崩溃残留 {rec} 行，已按批次+分片清理")
            control.shard_begin(tgt, batch_id, no)

            t0 = time.perf_counter()
            read, written = _process_shard(src, tgt, cfg, writer, sh, batch_id, page_hook)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            if fault and fault_shard == no:
                _inject(fault, batch_id, no, log, rows=written)
            control.shard_data_committed(tgt, batch_id, no, read, written)
            control.shard_checkpoint(tgt, batch_id, no, elapsed_ms)
            stats["read"] += read
            stats["written"] += written
            log(f"[shard {no}/{len(shards)}] 读 {read} 写 {written} 已提交")
    else:
        while True:
            sh = control.claim_shard(tgt, batch_id, worker)
            if not sh:
                break
            no = sh["shard_no"]
            rec = _recover_residual(cfg, tgt, batch_id, no)
            stats["recovered_rows"] += rec
            t0 = time.perf_counter()
            read, written = _process_shard(src, tgt, cfg, writer, sh, batch_id, page_hook)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            control.shard_data_committed(tgt, batch_id, no, read, written)
            control.shard_checkpoint(tgt, batch_id, no, elapsed_ms)
            stats["read"] += read
            stats["written"] += written
            log(f"[{worker}][shard {no}/{len(shards)}] 读 {read} 写 {written} 已提交")

    sm = control.shard_summary(tgt, batch_id)
    if sm.get("total", 0) and sm.get("committed", 0) == sm.get("total", 0):
        # v2.0.1：状态全 committed ≠ 数据真落库。分片空转（数据被别的批次覆盖、
        # 并发冲突）时以前也会标 committed，L1 PASS、页面显示「已完成」。
        if sm.get("rows_written", 0) == 0:
            control.mark_failed(
                tgt, batch_id,
                "完成校验失败：分片全部 committed 但写入 0 行（数据可能被其它批次覆盖或分片空转）")
            log(f"[fail] 批次 {batch_id} 分片全部 committed 但写入 0 行，已标记 failed")
            return stats
        if not (batch and batch["status"] == "committed"):
            control.set_batch_status(tgt, batch_id, "committed")
            control.audit(tgt, batch_id, "BATCH_COMMITTED", f"rows={stats['written']}")
        log(f"[done] 批次 {batch_id} 提交完成，共写入 {stats['written']} 行")
    else:
        log(f"[wait] 批次 {batch_id} 仍有未完成分片：{sm}")
    return stats


def _process_shard(src: Db, tgt: Db, cfg: JobConfig, writer, sh: dict,
                   batch_id: str, page_hook) -> tuple[int, int]:
    """一个分片的数据事务：读源端分页 → 写入目标端 → 提交（T2）。"""
    read = written = 0
    with tgt.transaction():
        for page in iter_rows(src, cfg, sh, on_page=page_hook):
            written += writer(tgt, page, batch_id, sh["shard_no"], utc_now())
            read += len(page)
    return read, written


def run_parallel(cfg: JobConfig, workers: int = 2, batch_id: str | None = None, log=print) -> dict:
    """多进程跑同一批次：每个子进程用 claim_shard 抢占 pending 分片。

    v3.0.2：整作业单实例锁在父进程拿（job_lock）；worker 子进程各是独立会话、不重复拿锁。
    """
    if cfg.commit_mode == "single":
        raise RuntimeError("commit.mode=single 不支持多进程")
    with job_lock(cfg):
        return _run_parallel_locked(cfg, workers, batch_id, log)


def _run_parallel_locked(cfg: JobConfig, workers: int, batch_id: str | None, log) -> dict:
    import multiprocessing as mp

    batch_id = prepare_batch(cfg, batch_id, log)
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_worker_entry, args=(cfg, batch_id, f"w{i + 1}", q))
             for i in range(workers)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()

    agg = {"batch_id": batch_id, "read": 0, "written": 0, "skipped_shards": 0,
           "recovered_rows": 0, "shards": 0, "workers_used": [], "errors": []}
    for _ in procs:
        try:
            item = q.get(timeout=30)
        except Exception:
            continue
        if not item.get("ok"):
            agg["errors"].append(item.get("error"))
            continue
        agg["read"] += item.get("read", 0)
        agg["written"] += item.get("written", 0)
        agg["skipped_shards"] += item.get("skipped_shards", 0)
        agg["recovered_rows"] += item.get("recovered_rows", 0)
        agg["shards"] = max(agg["shards"], item.get("shards", 0))
        agg["workers_used"].append(item.get("worker"))
    if agg["errors"]:
        msg = "；".join(str(e) for e in agg["errors"])
        try:
            tgt = Db(cfg.target_dsn)
            try:
                control.ensure_control(tgt)
                control.mark_failed(tgt, batch_id, f"并行执行失败：{msg}")
            finally:
                tgt.close()
        except Exception:
            pass
        raise RuntimeError(msg)
    log(f"[parallel] {workers} 个进程完成批次 {batch_id}，共写入 {agg['written']} 行")
    return agg


def _worker_entry(cfg: JobConfig, batch_id: str, worker: str, q) -> None:
    try:
        st = run(cfg, batch_id=batch_id, worker=worker, log=lambda *a, **k: None)
        q.put({"ok": True, "worker": worker, **st})
    except BaseException as e:  # noqa: BLE001 - 子进程里必须把异常带回父进程
        q.put({"ok": False, "worker": worker, "error": f"{type(e).__name__}: {e}"})

def _process_single(src: Db, tgt: Db, cfg: JobConfig, writer, sh: dict, page_hook,
                    batch_id: str = "SINGLE") -> int:
    """single 模式写一页。v2.0.1：批次号用真实 batch_id（以前写死 "SINGLE"，
    回滚、对账、审计都找不到这批行）。"""
    n = 0
    for page in iter_rows(src, cfg, sh, on_page=page_hook):
        n += writer(tgt, page, batch_id, sh["shard_no"], utc_now())
    return n

def _clear_batch_rows(cfg: JobConfig, tgt: Db, batch_id: str) -> int:
    """清掉本批已落库的行（v2.0.1，single 恢复专用）；没批次列时无法定位，返回 0。"""
    if not cfg.tech_columns:
        return 0
    t = cfg.target_table
    n = tgt.scalar(f"SELECT COUNT(*) FROM {t} WHERE _batch_id=?", (batch_id,)) or 0
    if n:
        with tgt.transaction():
            tgt.execute(f"DELETE FROM {t} WHERE _batch_id=?", (batch_id,))
        control.audit(tgt, batch_id, "RECOVER_SINGLE_RESET", f"deleted={n}")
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

    # v3.0.1：本批创建（_first_batch_id=本批）、后来又被更晚批次覆盖掉的行 —— 以前看不出来，
    # conflicts 恒为 0。现在把「本批创建但当前归属已是别的批次」的行也计进 conflicts（只统计、不删）。
    if cfg.tech_columns and has_first_batch_column(tgt, t):
        conflicts += tgt.scalar(
            f"SELECT COUNT(*) FROM {t} WHERE _first_batch_id=? AND _batch_id<>?",
            (batch_id, batch_id)) or 0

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
    except Exception as e:  # noqa: BLE001
        # v2.0.1：只有「表不存在」（42P01，v0.1 的库里没有前镜像表）才退回
        # 「只删不还原」的旧行为。其它异常（连接断、权限不足、SQL 错）以前
        # 也被吞成 []，回滚就静默变成“只删不还原”，旧值永久丢失。
        if getattr(e, "pgcode", None) == "42P01":
            return []
        raise
    seen: dict[str, dict] = {}
    for r in rows:
        # v2.0.1：崩溃恢复重跑分片时，upsert 会覆盖本批自己上一次写的行，
        # 也就会存下一条「_batch_id 就是本批」的前镜像。这种镜像不是「覆盖前的旧值」，
        # 回滚时不能写回去 —— 否则删完本批行又冒出一批孤儿（演示里会看到「剩余 2000 行」）。
        try:
            prev = json.loads(r["row_json"])
        except Exception:
            prev = {}
        if prev.get("_batch_id") == batch_id:
            continue
        seen.setdefault(r["key_json"], r)
    return list(seen.values())


def _restore_one(tgt: Db, cfg: JobConfig, img: dict) -> None:
    row = json.loads(img["row_json"])
    # 恢复时重算指纹：JSON 往返会改变数值表示（123.40 与 123.4）
    if "_row_hash" in row:
        row["_row_hash"] = row_hash([row.get(c) for c in cfg.columns])
    # v3.0.1：升级前的旧镜像里没有 _first_batch_id → 用行上的 _batch_id 顶上（那时它就是首次批次）
    if cfg.tech_columns and not row.get("_first_batch_id"):
        row["_first_batch_id"] = row.get("_batch_id") or ""
    cols = [c for c in cfg.target_columns if c in row]
    marks = ", ".join(["?"] * len(cols))
    tgt.execute(
        f"INSERT INTO {cfg.target_table} ({', '.join(cols)}) VALUES ({marks})",
        [row[c] for c in cols],
    )