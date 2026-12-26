"""跑批前预检：把"跑起来才发现"的结构问题提前到写数据之前。

对应台账里的 P-17（目标表结构与文档不一致）、P-19（必填控制列缺值）、
P-22（源端空表静默清空）。
"""
from __future__ import annotations

from syncguard import dbprobe
from syncguard.config import JobConfig
from syncguard.db import Db
from syncguard.extract import plan_shards

INFO, WARN, FAIL = "INFO", "WARN", "FAIL"


def table_exists(db: Db, name: str) -> bool:
    return (db.scalar(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_name = ?", (name,)) or 0) == 1


def columns_of(db: Db, name: str) -> list[str]:
    return [r["column_name"] for r in db.rows(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = ? ORDER BY ordinal_position",
        (name,))]


def has_unique_on(db: Db, name: str) -> bool:
    # 用正则而不是 ILIKE '%UNIQUE%'：字面量 % 在 psycopg2 参数展开时会报错
    sql = db.scalar(
        "SELECT indexdef FROM pg_indexes "
        "WHERE schemaname = current_schema() AND tablename = ? AND indexdef ~* 'unique'", (name,))
    return bool(sql)


def preflight(cfg: JobConfig) -> list[dict]:
    checks: list[dict] = []

    def add(level, code, msg):
        checks.append({"level": level, "code": code, "message": msg})

    src = Db(cfg.source_dsn)
    tgt = Db(cfg.target_dsn)

    src_info = dbprobe.relation(src, cfg.source_table)
    if src_info is None:
        add(FAIL, "PRE-01", f"源表不存在：{cfg.source_table}")
        return checks
    if not dbprobe.can(src, cfg.source_table, "SELECT"):
        add(FAIL, "PRE-01",
            f"源表存在，但当前账号 {dbprobe.current_user(src)} 没有 SELECT 权限："
            f"{cfg.source_table}（属主 {src_info.get('owner')}）")
        return checks
    tgt_info = dbprobe.relation(tgt, cfg.target_table)
    if tgt_info is None:
        add(FAIL, "PRE-02", f"目标表不存在：{cfg.target_table}（先执行 init）")
        return checks
    add(INFO, "PRE-01", f"源表存在：{cfg.source_table}")
    add(INFO, "PRE-02", f"目标表存在：{cfg.target_table}")
    if tgt_info.get("is_owner"):
        add(INFO, "PRE-11", f"目标表属主：{tgt_info.get('owner')}（当前账号可改结构）")
    else:
        add(WARN, "PRE-11",
            f"目标表属主是 {tgt_info.get('owner')}，当前账号 {dbprobe.current_user(tgt)} 非属主："
            "写入不受影响；init / 建索引会被跳过并提示让属主补")

    src_cols = set(columns_of(src, cfg.source_table))
    tgt_cols = set(columns_of(tgt, cfg.target_table))
    miss_src = [c for c in cfg.columns if c not in src_cols]
    add(FAIL if miss_src else INFO, "PRE-03",
        f"源端缺少字段：{miss_src}" if miss_src else f"源端字段齐全（{len(cfg.columns)} 列）")

    need_tgt = cfg.target_columns
    miss_tgt = [c for c in need_tgt if c not in tgt_cols]
    add(FAIL if miss_tgt else INFO, "PRE-04",
        f"目标端缺少字段：{miss_tgt}" if miss_tgt else f"目标端字段齐全（{len(need_tgt)} 列，含技术列）")

    if cfg.write_mode == "upsert":
        ok = has_unique_on(tgt, cfg.target_table)
        add(INFO if ok else FAIL, "PRE-05",
            "目标端存在唯一索引，UPSERT 可用" if ok else "UPSERT 需要目标端唯一索引，当前缺失")

    nulls = src.scalar(f"SELECT COUNT(*) FROM {cfg.source_table} WHERE {cfg.shard_column} IS NULL") or 0
    add(WARN if nulls else INFO, "PRE-06",
        f"分片列存在 {nulls} 行空值，这些行不会被任何分片覆盖" if nulls else "分片列无空值")

    key_sql = ", ".join(cfg.key)
    dup = src.scalar(
        f"SELECT COUNT(*) FROM (SELECT {key_sql} FROM {cfg.source_table} "
        f"GROUP BY {key_sql} HAVING COUNT(*) > 1) x") or 0
    add(WARN if dup else INFO, "PRE-07",
        f"源端存在 {dup} 组重复业务主键，UPSERT 会合并，对账 L3 会如实报出" if dup
        else "源端业务主键无重复")

    shards = plan_shards(src, cfg)
    total = src.scalar(f"SELECT COUNT(*) FROM {cfg.source_table}") or 0
    add(INFO, "PRE-08", f"源端 {total} 行，按 shard_size={cfg.shard_size} 切分为 {len(shards)} 个分片")
    if not shards and cfg.empty_source == "abort":
        add(FAIL, "PRE-09", "源端为空且配置为 abort：本次跑批会被熔断（这是预期行为）")

    before = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}") or 0
    add(INFO, "PRE-10", f"目标端现有 {before} 行（v1 不做整表覆盖，只追加/合并）")
    return checks