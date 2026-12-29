"""企业模型：主题聚合（架构图：数据服务 → 企业模型）。

把明细表（存储层 dwd_*）按维度汇总成主题表：

    group_by: [dept_code]
    null_label: 未知        # 可选：NULL 维度归入该字面量分组（不配置则保留 NULL 分组行）
    metrics:
      - {name: visit_cnt, fn: count, column: "*", dtype: integer}
      - {name: amount_sum, fn: sum, column: amount, dtype: numeric}

只支持白名单聚合函数 count / sum / avg / min / max（不执行任意 SQL 表达式）。
配置 null_label 后 SELECT 为 COALESCE(col, '标签') AS col、GROUP BY 用同一表达式
（不静默过滤 NULL，汇总行数与指标守恒；字面量里的单引号转义为两个单引号）。
注意：null_label 作用于全部 group_by 列，要求这些列为文本类型（整型维度不适用）。
重跑 = DROP + CREATE + INSERT（幂等）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

from syncguard import dbprobe
from syncguard.db import Db
from syncguard.sqltypes import sql_type as _sql_type

FNS = {"count", "sum", "avg", "min", "max"}


class AggregateError(RuntimeError):
    pass


@dataclass
class Metric:
    name: str
    fn: str
    column: str = "*"
    dtype: str = "numeric"


@dataclass
class AggregateJob:
    path: str
    name: str
    description: str
    layer: str
    source_dsn: str
    source_table: str
    target_dsn: str
    target_table: str
    group_by: list[str] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)
    null_label: str | None = None


def load_aggregate_job(path: str) -> AggregateJob:
    path = os.path.abspath(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise AggregateError(f"找不到聚合作业：{path}") from e
    if str(raw.get("kind") or "") != "aggregate":
        raise AggregateError(f"{os.path.basename(path)} 不是聚合作业（需要 kind: aggregate）")
    base = os.path.dirname(path)
    src = raw.get("source") or {}
    tgt = raw.get("target") or {}
    null_label = None
    if "null_label" in raw:
        v = raw["null_label"]
        if not isinstance(v, str) or not v.strip():
            raise AggregateError(f"null_label 必须是非空字符串：{v!r}（不用就删掉该字段）")
        null_label = v
    try:
        job = AggregateJob(
            path=path, name=str(raw["name"]), description=raw.get("description", ""),
            layer=str(raw.get("layer") or "企业模型"),
            source_dsn=src["dsn"], source_table=src["table"],
            target_dsn=tgt["dsn"], target_table=tgt["table"],
            group_by=list(raw.get("group_by") or []),
            metrics=[Metric(name=str(m["name"]), fn=str(m["fn"]).lower(),
                            column=str(m.get("column") or "*"),
                            dtype=str(m.get("dtype") or "numeric"))
                     for m in raw.get("metrics") or []],
            null_label=null_label,
        )
    except KeyError as e:
        raise AggregateError(f"聚合作业缺少配置：{e}") from e
    if not job.group_by:
        raise AggregateError("聚合作业需要 group_by")
    if not job.metrics:
        raise AggregateError("聚合作业需要 metrics")
    for m in job.metrics:
        if m.fn not in FNS:
            raise AggregateError(f"不支持的聚合函数：{m.fn}（支持 {'/'.join(sorted(FNS))}）")
    return job


def _sql_literal(text: str) -> str:
    """SQL 字符串字面量：单引号转义为两个单引号。"""
    return "'" + text.replace("'", "''") + "'"


def sql_of(job: AggregateJob) -> str:
    if job.null_label is None:
        selects = list(job.group_by)
        group = list(job.group_by)
    else:
        lit = _sql_literal(job.null_label)
        selects = [f"COALESCE({c}, {lit}) AS {c}" for c in job.group_by]
        group = [f"COALESCE({c}, {lit})" for c in job.group_by]
    ms = ", ".join(f"{m.fn.upper()}({m.column}) AS {m.name}" for m in job.metrics)
    return f"SELECT {', '.join(selects)}, {ms} FROM {job.source_table} GROUP BY {', '.join(group)}"


def run(job: AggregateJob) -> dict:
    src = Db(job.source_dsn)
    tgt = Db(job.target_dsn)
    try:
        sql = sql_of(job)
        rows = src.rows(sql)
        cols = list(job.group_by) + [m.name for m in job.metrics]
        ddl = ", ".join(
            [f"{c} TEXT" for c in job.group_by] +
            [f"{m.name} {_sql_type(m.dtype)}" for m in job.metrics])
        dbprobe.require_owner(tgt, job.target_table, "重建")
        tgt.execute(f"DROP TABLE IF EXISTS {job.target_table}")
        tgt.execute(f"CREATE TABLE {job.target_table} ({ddl})")
        if rows:
            vals = [tuple(r.get(c) for c in cols) for r in rows]
            tgt.bulk_write(f"INSERT INTO {job.target_table} ({', '.join(cols)})",
                           "", len(cols), vals)
        return {"job": job.name, "table": job.target_table, "rows": len(rows),
                "layer": job.layer, "sql": sql}
    finally:
        src.close()
        tgt.close()
