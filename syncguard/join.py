"""融合中间层：跨域融合（两表等值关联成宽表）。

    left:  {dsn, table, alias}
    right: {dsn, table, alias}
    on:    [左列, 右列]
    how:   left | inner            # 默认 left：左表全保留，右表缺的补 NULL
    columns: [v.visit_id, l.hgb]   # 输出列白名单：<alias>.<列名>
    target: {dsn, table}

- 不执行任意 SQL 表达式：只做等值关联，列名必须写成 <alias>.<列名>
- left / right 各一个 Db 连接，可跨库；关联在内存里做哈希
- 重跑 = DROP + CREATE + INSERT（幂等）
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import yaml

from syncguard import dbprobe
from syncguard.db import Db
from syncguard.sqltypes import sql_type as _sql_type

HOWS = {"left", "inner"}


class JoinError(RuntimeError):
    pass


@dataclass
class JoinSide:
    dsn: str
    table: str
    alias: str


@dataclass
class JoinJob:
    path: str
    name: str
    description: str
    layer: str
    left: JoinSide
    right: JoinSide
    on_left: str
    on_right: str
    how: str
    columns: list[tuple[str, str]]        # [(left|right, 列名)]
    target_dsn: str
    target_table: str


def _side(raw: dict, base: str, default_alias: str, label: str) -> JoinSide:
    try:
        return JoinSide(raw["dsn"], str(raw["table"]),
                        str(raw.get("alias") or default_alias))
    except KeyError as e:
        raise JoinError(f"融合作业 {label} 缺少配置：{e}") from e


def load_join_job(path: str) -> JoinJob:
    path = os.path.abspath(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise JoinError(f"找不到融合作业：{path}") from e
    if str(raw.get("kind") or "") != "join":
        raise JoinError(f"{os.path.basename(path)} 不是融合作业（需要 kind: join）")
    base = os.path.dirname(path)

    left = _side(raw.get("left") or {}, base, "l", "left")
    right = _side(raw.get("right") or {}, base, "r", "right")
    if left.alias == right.alias:
        raise JoinError("left 和 right 的 alias 不能相同")

    on_raw = raw.get("on")
    if on_raw is None:                     # YAML 1.1：不加引号的 on: 会被 PyYAML 解析成 True 键
        on_raw = raw.get(True)
    on = [str(x) for x in (on_raw or [])]
    if len(on) != 2 or not all(on):
        raise JoinError("on 需要 [左列, 右列] 两个列名")

    cols: list[tuple[str, str]] = []
    for item in raw.get("columns") or []:
        s = str(item).strip()
        alias, _, col = s.partition(".")
        if not col:
            raise JoinError(f"列要写成 <alias>.<列名>：{s}")
        if alias == left.alias:
            cols.append(("left", col))
        elif alias == right.alias:
            cols.append(("right", col))
        else:
            raise JoinError(f"未知别名 {alias}（left={left.alias} / right={right.alias}）：{s}")
    if not cols:
        raise JoinError("融合作业需要 columns")
    names = [c for _, c in cols]
    if len(names) != len(set(names)):
        raise JoinError(f"输出列名重复：{names}")

    how = str(raw.get("how") or "left").lower()
    if how not in HOWS:
        raise JoinError(f"不支持的 how：{how}（支持 left / inner）")

    tgt = raw.get("target") or {}
    try:
        target_dsn = tgt["dsn"]
        target_table = str(tgt["table"])
    except KeyError as e:
        raise JoinError(f"融合作业缺少 target 配置：{e}") from e

    return JoinJob(
        path=path, name=str(raw.get("name") or os.path.splitext(os.path.basename(path))[0]),
        description=str(raw.get("description") or ""),
        layer=str(raw.get("layer") or "融合中间层"),
        left=left, right=right, on_left=on[0], on_right=on[1], how=how,
        columns=cols, target_dsn=target_dsn, target_table=target_table,
    )


def _dtype(vals) -> str:
    seen_num = False
    seen_int = True
    for v in vals:
        if v is None:
            continue
        if isinstance(v, bool):
            return "text"
        if isinstance(v, float):
            seen_num = True
            seen_int = False
        elif isinstance(v, int):
            seen_num = True
        else:
            return "text"
    if not seen_num:
        return "text"
    return "integer" if seen_int else "numeric"


def run(job: JoinJob) -> dict:
    ldb = Db(job.left.dsn)
    rdb = Db(job.right.dsn)
    tdb = Db(job.target_dsn)
    try:
        lcols = [c for side, c in job.columns if side == "left"]
        rcols = [c for side, c in job.columns if side == "right"]
        lsel = list(dict.fromkeys([job.on_left] + lcols))
        rsel = list(dict.fromkeys([job.on_right] + rcols))
        lrows = ldb.rows(f"SELECT {', '.join(lsel)} FROM {job.left.table}")
        rrows = rdb.rows(f"SELECT {', '.join(rsel)} FROM {job.right.table}")

        index: dict = {}
        for r in rrows:
            index.setdefault(r[job.on_right], []).append(r)

        names = [c for _, c in job.columns]
        out: list[tuple] = []
        for l in lrows:
            keys = index.get(l[job.on_left])
            if keys:
                for r in keys:
                    out.append(tuple((l if side == "left" else r).get(c) for side, c in job.columns))
            elif job.how == "left":
                out.append(tuple(l.get(c) if side == "left" else None for side, c in job.columns))

        dtypes = [_dtype(v[i] for v in out) for i in range(len(names))]
        ddl = ", ".join(f"{n} {_sql_type(dt)}" for n, dt in zip(names, dtypes))
        dbprobe.require_owner(tdb, job.target_table, "重建")
        tdb.execute(f"DROP TABLE IF EXISTS {job.target_table}")
        tdb.execute(f"CREATE TABLE {job.target_table} ({ddl})")
        if out:
            tdb.bulk_write(f"INSERT INTO {job.target_table} ({', '.join(names)})", "",
                           len(names), out)
        return {"job": job.name, "table": job.target_table, "rows": len(out),
                "layer": job.layer, "how": job.how,
                "left_rows": len(lrows), "right_rows": len(rrows)}
    finally:
        ldb.close()
        rdb.close()
        tdb.close()
