"""作业配置：一份 YAML 描述一个同步对象。

设计原则：配置里不出现任何真实库名、表名、账号；只描述
"源端表结构 → 目标端表结构 → 同步策略"。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import yaml


class ConfigError(RuntimeError):
    pass

# v2.0.1：标识符白名单下沉到配置层。
# 以前只有 Web 侧「新建作业」校验表名 / 字段名，手写 YAML、映射规格、以及
# update_job 保留下来的旧键都能绕过去，表名 / 列名会直接拼进 DDL 与 SQL。
# 这里统一收口：表名允许 table 或 schema.table 两段，字段名只允许普通标识符。
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")

def check_ident(kind: str, name: object) -> None:
    if not isinstance(name, str) or not IDENT_RE.match(name):
        raise ConfigError(
            f"{kind} 不合法：{name!r}（只允许字母、数字、下划线，且不能以数字开头）"
        )

def check_table(kind: str, name: object) -> None:
    if not isinstance(name, str) or not TABLE_RE.match(name):
        raise ConfigError(f"{kind} 不合法：{name!r}（允许 table 或 schema.table）")


@dataclass
class JobConfig:
    path: str
    name: str
    description: str
    source_dsn: str
    source_table: str
    target_dsn: str
    target_table: str
    key: list[str]
    columns: list[str]
    shard_column: str
    shard_size: int
    page_size: int
    page_mode: str          # keyset | offset
    write_mode: str         # upsert | insert
    unique_key: bool
    tech_columns: bool
    empty_source: str       # abort | allow
    commit_mode: str        # per_shard | single
    run_dir: str
    quality_rules: list[dict] = None   # 数据质量规则（可空）
    mapping: object = None             # 映射规格（v0.5，可空）
    layer: str = ""                     # 数据分层（接口层/存储层/轻度/融合/中度/企业模型/信息子层）
    # v2.0.1：源端行数较上一批的跌幅阈值；低于它就按 empty_source 熔断。
    # 0 表示不检查（上游本来就只保留近 N 天、或确实要整体缩量时关掉）。
    min_rows_ratio: float = 0.5
    # v4.0.0：账号隔离 —— 这次运行归哪个账号（写进 ctl_batch.owner）。
    # 空串 = 未指定（CLI / 旧调用），批次 owner 记为 NULL。
    owner: str = ""

    @property
    def tech_cols(self) -> list[str]:
        # v3.0.1：_first_batch_id = 首次写入这一行的批次（upsert 覆盖不改）；_batch_id = 最后一次写入的批次。
        # 顺序即 INSERT 的列顺序（与 schema.target_ddl / mapping.ddl 的列顺序一致）。
        return (["_batch_id", "_first_batch_id", "_shard_no", "_row_hash", "_loaded_at"]
                if self.tech_columns else [])

    @property
    def target_columns(self) -> list[str]:
        return list(self.columns) + self.tech_cols

    def run_path(self, *parts: str) -> str:
        p = os.path.join(self.run_dir, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p


def _pick_dsn(side: dict, side_name: str) -> str:
    """source/target 的连接来源：dsn 与 connection 二选一。"""
    dsn = side.get("dsn")
    conn = side.get("connection")
    if dsn and conn:
        raise ConfigError(f"{side_name} 只能二选一：dsn 或 connection（当前两个都写了）")
    if conn:
        from syncguard import connstore
        try:
            return connstore.find(conn).dsn
        except connstore.ConnError as e:
            raise ConfigError(
                f"{side_name}.connection 解析失败：{e}。先跑 syncguard conn list 看看有哪些连接"
            ) from e
    if not dsn:
        raise ConfigError(f"{side_name} 必须提供 dsn 或 connection")
    return dsn

def load_job(path: str) -> JobConfig:
    path = os.path.abspath(path)
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    base = os.path.dirname(path)
    try:
        src = raw["source"]
        tgt = raw["target"]
        write = raw.get("write", {})
        shard = raw.get("shard", {})
        page = raw.get("page", {})
        commit = raw.get("commit", {})
        cfg = JobConfig(
            path=path,
            name=raw["name"],
            description=raw.get("description", ""),
            source_dsn=_pick_dsn(src, "source"),
            source_table=src["table"],
            target_dsn=_pick_dsn(tgt, "target"),
            target_table=tgt["table"],
            key=list(raw["key"]),
            columns=list(raw["columns"]),
            shard_column=shard.get("column", "row_id"),
            shard_size=int(shard.get("size", 5000)),
            page_size=int(page.get("size", 1000)),
            page_mode=str(page.get("mode", "keyset")),
            write_mode=str(write.get("mode", "upsert")),
            unique_key=bool(write.get("unique_key", True)),
            tech_columns=bool(write.get("tech_columns", True)),
            empty_source=str(write.get("empty_source", "abort")),
            commit_mode=str(commit.get("mode", "per_shard")),
            run_dir=os.path.normpath(os.path.join(base, raw.get("run_dir", "runs"))),
            quality_rules=list((raw.get("quality") or {}).get("rules") or []),
            layer=str(raw.get("layer") or ""),
            min_rows_ratio=float(write.get("min_rows_ratio", 0.5)),
        )
    except KeyError as e:
        raise ConfigError(f"配置缺少必填字段：{e}") from e

    if cfg.write_mode not in ("upsert", "insert"):
        raise ConfigError("write.mode 只能是 upsert 或 insert")
    if cfg.page_mode not in ("keyset", "offset"):
        raise ConfigError("page.mode 只能是 keyset 或 offset")
    if cfg.commit_mode not in ("per_shard", "single"):
        raise ConfigError("commit.mode 只能是 per_shard 或 single")
    if cfg.write_mode == "upsert" and not cfg.unique_key:
        raise ConfigError("upsert 必须要求 write.unique_key=true")
    if not 0 <= cfg.min_rows_ratio <= 1:
        raise ConfigError("write.min_rows_ratio 取值 0~1（0 表示不做源端缩水检查）")
    if cfg.shard_column not in cfg.columns:
        raise ConfigError("shard.column 必须出现在 columns 中")
    for k in cfg.key:
        if k not in cfg.columns:
            raise ConfigError(f"业务主键 {k} 不在 columns 中")
    # v2.0.1：所有入口（CLI / Web / 映射）都走这里，标识符在这里挡一次就够
    check_table("source.table", cfg.source_table)
    check_table("target.table", cfg.target_table)
    check_ident("shard.column", cfg.shard_column)
    for c in cfg.columns:
        check_ident("columns 里的字段", c)
    for k in cfg.key:
        check_ident("key", k)
    _validate_quality(cfg.quality_rules or [], cfg)
    return cfg
_QUALITY_TYPES = ("not_null", "domain", "range", "unique")


def _validate_quality(rules: list, cfg: "JobConfig") -> None:
    """质量规则在加载时就校验，避免跑完才在 SQL 里炸。"""
    seen = set()
    for i, r in enumerate(rules):
        if not isinstance(r, dict):
            raise ConfigError(f"quality.rules[{i}] 必须是对象")
        rid = r.get("id")
        if not rid:
            raise ConfigError(f"quality.rules[{i}] 缺少 id")
        if rid in seen:
            raise ConfigError(f"quality.rules 里的 id 重复：{rid}")
        seen.add(rid)
        kind = r.get("type")
        if kind not in _QUALITY_TYPES:
            raise ConfigError(f"规则 {rid}: type 只能是 {'/'.join(_QUALITY_TYPES)}")
        if str(r.get("severity", "fail")).lower() not in ("fail", "warn"):
            raise ConfigError(f"规则 {rid}: severity 只能是 fail 或 warn")
        cols = []
        if kind == "unique":
            cols = list(r.get("columns") or ([r["column"]] if r.get("column") else []))
            if not cols:
                raise ConfigError(f"规则 {rid}: unique 需要 columns")
        else:
            if not r.get("column"):
                raise ConfigError(f"规则 {rid}: 缺少 column")
            cols = [r["column"]]
        for c in cols:
            if c not in cfg.columns:
                raise ConfigError(f"规则 {rid}: 字段 {c} 不在 columns 中")
        if kind == "domain" and not r.get("allowed"):
            raise ConfigError(f"规则 {rid}: domain 需要 allowed 列表")
        if kind == "range" and r.get("min") is None and r.get("max") is None:
            raise ConfigError(f"规则 {rid}: range 至少需要 min 或 max")