"""字段映射 + 码值映射（v0.5，先验证 PG→PG）。

设计约束
--------
1. 只支持 5 种转换：直取 / 常量 / 类型转换 / 码值映射 / 拼接，**不执行任意 SQL 表达式**。
2. 映射在**抽取阶段**完成，写出、分片、双提交点、四层对账全部复用现有引擎。
3. 码值映射查目标库的 std_code_item；未命中置 NULL 并计数，不静默放过。

规格示例
--------
    name: outpatient_diag_map
    source: {connection: demo_pg_src, table: src_visit_diag}
    target: {connection: demo_pg_dst, table: dwd_visit_diag_map}
    key: [visit_id, diag_seq]
    fields:
      - {target: visit_id, source: visit_id, type: text, not_null: true}
      - {target: gender_name, source: gender, type: text, code_map: GENDER}
      - {target: amount, source: amount, type: "numeric(12,2)", cast: true}
      - {target: src_system, const: outpatient, type: text}
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

from syncguard import dbprobe
from syncguard.config import ConfigError, JobConfig, _pick_dsn, check_ident, check_table
from syncguard.db import Db

ALLOWED_TYPES = ("text", "integer", "bigint", "numeric(12,2)", "numeric(18,4)",
                 "date", "timestamp", "boolean")
# 分片列必须是整数列：引擎按整数区间切片（extract.plan_shards 里直接 int(MIN(col))）
_INT_TYPES = ("smallint", "integer", "bigint", "int", "int2", "int4", "int8",
              "serial", "bigserial", "smallserial")
_SQL_TYPES = {
    "text": "TEXT", "integer": "INTEGER", "bigint": "BIGINT",
    "numeric(12,2)": "NUMERIC(12,2)", "numeric(18,4)": "NUMERIC(18,4)",
    "date": "DATE", "timestamp": "TIMESTAMP", "boolean": "BOOLEAN",
}


class MappingError(RuntimeError):
    pass


@dataclass
class FieldRule:
    target: str
    type: str
    source: str | None = None
    const: object = None
    concat: list[str] | None = None
    sep: str = ""
    code_map: str | None = None
    cast: bool = False
    not_null: bool = False
    has_const: bool = False

    @property
    def kind(self) -> str:
        if self.source:
            return "source"
        if self.concat:
            return "concat"
        if self.has_const:
            return "const"
        return "none"


@dataclass
class MappingSpec:
    path: str
    name: str
    source_dsn: str
    source_table: str
    target_dsn: str
    target_table: str
    key: list[str]
    fields: list[FieldRule]
    shard_column: str = "row_id"
    shard_size: int = 5000
    page_size: int = 1000
    run_dir: str = ""
    miss: dict = field(default_factory=dict)
    _code_index: dict | None = None

    # ---------- 结构 ----------
    def source_columns(self) -> list[str]:
        cols = [self.shard_column]
        for f in self.fields:
            if f.source and f.source not in cols:
                cols.append(f.source)
            for c in (f.concat or []):
                if c not in cols:
                    cols.append(c)
        return cols

    def target_columns(self) -> list[str]:
        return [f.target for f in self.fields]

    # ---------- 码值 ----------
    def load_codes(self) -> dict:
        """一次性把用到的码表读进内存：{set_code: {code: name}}。"""
        if self._code_index is not None:
            return self._code_index
        sets = sorted({f.code_map for f in self.fields if f.code_map})
        idx: dict[str, dict] = {s: {} for s in sets}
        if sets:
            tgt = Db(self.target_dsn)
            marks = ", ".join(["?"] * len(sets))
            for r in tgt.rows(
                f"SELECT set_code, code, name FROM std_code_item WHERE set_code IN ({marks})",
                tuple(sets),
            ):
                idx[r["set_code"]][str(r["code"])] = r["name"]
        self._code_index = idx
        return idx

    # ---------- 转换 ----------
    def transform_row(self, row: dict) -> dict:
        idx = self.load_codes() if any(f.code_map for f in self.fields) else {}
        out: dict = {}
        for f in self.fields:
            if f.kind == "source":
                v = row.get(f.source)
            elif f.kind == "concat":
                parts = [str(row.get(c)) for c in f.concat if row.get(c) is not None]
                v = f.sep.join(parts) if parts else None
            elif f.kind == "const":
                v = f.const
            else:
                raise MappingError(f"字段 {f.target} 没有 source/const/concat")

            if f.code_map:
                k = None if v is None else str(v)
                table = idx.get(f.code_map, {})
                if k is not None and k not in table:
                    self.miss[f.code_map] = self.miss.get(f.code_map, 0) + 1
                v = table.get(k) if k is not None else None

            if f.cast:
                v = _cast(v, f.type)
            out[f.target] = v
        return out

    # ---------- 产出 ----------
    def ddl(self, tech_columns: bool = True) -> list[str]:
        cols = []
        for f in self.fields:
            cols.append(f"    {f.target} {_SQL_TYPES[f.type]}" + (" NOT NULL" if f.not_null else ""))
        if tech_columns:
            cols += ["    _batch_id TEXT NOT NULL", "    _first_batch_id TEXT",
                     "    _shard_no INTEGER NOT NULL",
                     "    _row_hash TEXT NOT NULL", "    _loaded_at TIMESTAMPTZ NOT NULL"]
        stmts = ["CREATE TABLE IF NOT EXISTS " + self.target_table + " (\n" + ",\n".join(cols) + "\n)"]
        stmts.append(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{self.target_table}_bk "
                     f"ON {self.target_table}({', '.join(self.key)})")
        if tech_columns:
            stmts.append(f"CREATE INDEX IF NOT EXISTS ix_{self.target_table}_batch "
                         f"ON {self.target_table}(_batch_id, _shard_no)")
        return stmts

    def to_job(self) -> JobConfig:
        return JobConfig(
            path=self.path, name=self.name, description="映射作业（v0.5）",
            source_dsn=self.source_dsn, source_table=self.source_table,
            target_dsn=self.target_dsn, target_table=self.target_table,
            key=list(self.key), columns=self.target_columns(),
            shard_column=self.shard_column, shard_size=self.shard_size,
            page_size=self.page_size, page_mode="keyset",
            write_mode="upsert", unique_key=True, tech_columns=True,
            empty_source="abort", commit_mode="per_shard",
            run_dir=self.run_dir, quality_rules=[], mapping=self,
        )


def _cast(v, type_name: str):
    if v is None:
        return None
    if type_name in ("integer", "bigint"):
        return int(v)
    if type_name.startswith("numeric"):
        from decimal import Decimal
        return Decimal(str(v))
    if type_name in ("text",):
        return str(v)
    if type_name == "boolean":
        if isinstance(v, bool):
            return v
        return str(v).lower() in ("1", "true", "t", "yes", "y")
    return v          # date / timestamp 交给驱动


def _field(raw: dict, i: int) -> FieldRule:
    if not isinstance(raw, dict):
        raise ConfigError(f"fields[{i}] 必须是对象")
    target = raw.get("target")
    if not target:
        raise ConfigError(f"fields[{i}] 缺少 target")
    type_name = str(raw.get("type") or "text")
    if type_name not in ALLOWED_TYPES:
        raise ConfigError(f"字段 {target}: type 只能是 {'/'.join(ALLOWED_TYPES)}")
    kinds = [k for k in ("source", "const", "concat") if k in raw]
    if len(kinds) != 1:
        raise ConfigError(f"字段 {target}: source / const / concat 必须且只能写一个")
    return FieldRule(
        target=target, type=type_name,
        source=raw.get("source"),
        const=raw.get("const"),
        concat=list(raw.get("concat") or []) or None,
        sep=str(raw.get("sep") or ""),
        code_map=raw.get("code_map"),
        cast=bool(raw.get("cast", False)),
        not_null=bool(raw.get("not_null", False)),
        has_const=("const" in raw),
    )


def load_mapping(path: str) -> MappingSpec:
    path = os.path.abspath(path)
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    base = os.path.dirname(path)
    try:
        src, tgt = raw["source"], raw["target"]
        fields = [_field(x, i) for i, x in enumerate(raw["fields"])]
        spec = MappingSpec(
            path=path,
            name=raw["name"],
            source_dsn=_pick_dsn(src, "source"),
            source_table=src["table"],
            target_dsn=_pick_dsn(tgt, "target"),
            target_table=tgt["table"],
            key=list(raw["key"]),
            fields=fields,
            shard_column=str((raw.get("shard") or {}).get("column") or "row_id"),
            shard_size=int((raw.get("shard") or {}).get("size") or 5000),
            page_size=int((raw.get("page") or {}).get("size") or 1000),
            run_dir=os.path.normpath(os.path.join(base, raw.get("run_dir") or "../runs_map")),
        )
    except KeyError as e:
        raise ConfigError(f"映射配置缺少必填字段：{e}") from e

    # v2.0.1：映射规格也是手写 YAML，不走 config.load_job —— 标识符同样在这里过一道白名单，
    # 否则 source/target 的表名、字段名（target / source / concat）能直接拼进 DDL 与 SQL。
    # 放在 names / key 校验之前：先报「不合法」的标识符，而不是绕一圈报「主键不在 fields 里」。
    check_table("source.table", spec.source_table)
    check_table("target.table", spec.target_table)
    check_ident("shard.column", spec.shard_column)
    for k in spec.key:
        check_ident("key", k)
    for f in spec.fields:
        check_ident("fields.target", f.target)
        if f.source:
            check_ident("fields.source", f.source)
        for c in (f.concat or []):
            check_ident("fields.concat", c)

    names = [f.target for f in spec.fields]
    if len(names) != len(set(names)):
        raise ConfigError("fields 里的 target 有重复")
    for k in spec.key:
        if k not in names:
            raise ConfigError(f"业务主键 {k} 不在 fields 的 target 里")
    return spec


def validate(spec: MappingSpec) -> list[dict]:
    """连库校验：表/列/主键/码表/类型。返回 [{level, code, message}]。"""
    checks: list[dict] = []

    def add(level, code, msg):
        checks.append({"level": level, "code": code, "message": msg})

    src = Db(spec.source_dsn)
    tgt = Db(spec.target_dsn)

    def cols_of(db: Db, table: str) -> list[str]:
        rows = db.rows(
            "SELECT column_name AS c FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name=?", (table,))
        return [r["c"] for r in rows]

    src_cols = cols_of(src, spec.source_table)
    if not src_cols:
        src_info = dbprobe.relation(src, spec.source_table)
        if src_info is not None:      # 表在，但当前账号读不到列 = 没有 SELECT 权限
            add("FAIL", "M001",
                f"源表存在，但当前账号 {dbprobe.current_user(src)} 没有 SELECT 权限："
                f"{spec.source_table}（属主 {src_info.get('owner')}）")
        else:
            add("FAIL", "M001", f"源表不存在：{spec.source_table}")
    else:
        add("PASS", "M001", f"源表存在：{spec.source_table}（{len(src_cols)} 列）")

    missing = [c for c in spec.source_columns() if c not in src_cols] if src_cols else []
    if missing:
        add("FAIL", "M002", f"源端缺少字段：{', '.join(missing)}")
    else:
        add("PASS", "M002", "映射引用的源端字段都存在")

    for k in spec.key:
        rule = next((f for f in spec.fields if f.target == k), None)
        if rule is None:
            add("FAIL", "M003", f"主键 {k} 不在 fields 里")
        elif rule.kind != "source" or not rule.source:
            add("FAIL", "M003", f"主键 {k} 必须是源字段直取（不能是常量 / 拼接）")
        elif rule.code_map:
            add("FAIL", "M003", f"主键 {k} 不能做码值映射（会改变主键值）")
    if not any(c["code"] == "M003" for c in checks):
        add("PASS", "M003", "主键都是源字段直取（允许改名映射）")

    sets = sorted({f.code_map for f in spec.fields if f.code_map})
    if sets:
        have = {r["set_code"] for r in tgt.rows("SELECT set_code FROM std_code_set")}
        miss = [s for s in sets if s not in have]
        if miss:
            add("FAIL", "M004", f"目标库缺少码表：{', '.join(miss)}（先跑 std --do seed）")
        else:
            add("PASS", "M004", f"码表齐全：{', '.join(sets)}")
    else:
        add("PASS", "M004", "未使用码值映射")

    tgt_info = dbprobe.relation(tgt, spec.target_table)
    tgt_cols = cols_of(tgt, spec.target_table)
    if tgt_info is not None and not tgt_cols:
        add("FAIL", "M005",
            f"目标表 {spec.target_table} 存在，但当前账号没有 SELECT 权限"
            f"（属主 {tgt_info.get('owner')}）")
    elif tgt_cols:
        add("PASS", "M005", f"目标表已存在：{spec.target_table}")
    else:
        add("WARN", "M005", f"目标表尚不存在，sync 时会按映射 DDL 新建：{spec.target_table}")

    # 属主 / 建表权限：表不是当前账号建的也能用（只写数据），但缺索引时建不了 → 提前说清
    user = dbprobe.current_user(tgt)
    if tgt_info is not None:
        if tgt_info.get("is_owner"):
            add("PASS", "M007",
                f"目标表 {spec.target_table} 属主是当前账号（{user}）：可自动补索引/结构")
        else:
            add("WARN", "M007",
                f"目标表 {spec.target_table} 属主是 {tgt_info.get('owner')}"
                f"（当前账号 {user} 非属主）：已存在的结构不动；缺索引/改结构会被跳过并提示让属主补")
    elif dbprobe.can_create_in_schema(tgt, spec.target_table):
        add("PASS", "M007", f"目标表尚不存在，当前账号（{user}）可在该 schema 建表")
    else:
        add("FAIL", "M007",
            f"目标表 {spec.target_table} 不存在，且当前账号 {user} 在该 schema 没有 CREATE 权限："
            "请让 DBA 建表或授权")

    bad = [f.target for f in spec.fields if f.type not in ALLOWED_TYPES]
    add("FAIL" if bad else "PASS", "M006",
        f"类型不支持：{', '.join(bad)}" if bad else "字段类型都在允许范围内")

    # 分片列必须是整数列：否则跑到 extract.plan_shards 才炸 ValueError: invalid literal for int()
    if src_cols:
        st = src.one(
            "SELECT data_type AS t FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name=? AND column_name=?",
            (spec.source_table, spec.shard_column)) or {}
        stype = str(st.get("t") or "")
        if not stype:
            add("FAIL", "M008", f"分片列 {spec.shard_column} 不在源表 {spec.source_table} 里")
        elif any(k in stype.lower() for k in _INT_TYPES):
            add("PASS", "M008", f"分片列 {spec.shard_column} 是整数列（{stype}）")
        else:
            add("FAIL", "M008",
                f"分片列必须是整数列（例如 row_id）：{spec.shard_column} 的类型是 {stype}")
    return checks