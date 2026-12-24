"""表级血缘 + 指标算法清单（架构图：数据管理 → 元数据管理）。

血缘来源：用户作业目录（SYNCGUARD_HOME/jobs）的 *.yaml ——
  - 同步作业：source.table → target.table
  - 映射规格：source.table → target.table（fields 型配置）
  - 指标作业：规则表里每个表单 → crf_<表单>（规则表 xlsx 的「目标表」列）

不连库，纯配置推导；推不出来的作业（配置坏了）跳过，不影响其它边。
"""
from __future__ import annotations

import os

import yaml

from syncguard import indicator as ind


def _load(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


def collect(jobs_dir: str) -> dict:
    """表级血缘：{nodes: [{table, in, out}], edges: [{from, to, kind, name, label}]}。"""
    edges: list[dict] = []
    for fn in sorted(os.listdir(jobs_dir)):
        if not fn.endswith(".yaml"):
            continue
        path = os.path.join(jobs_dir, fn)
        raw = _load(path)
        name = str(raw.get("name") or os.path.splitext(fn)[0])
        try:
            if str(raw.get("kind") or "") == "indicator":
                job = ind.load_indicator_job(path)
                book = ind.parse_rules(job.rules_file, job.rules_sheet)
                for m in book.modules:
                    edges.append({
                        "from": job.source_table, "to": m.target_table,
                        "kind": "indicator", "name": name,
                        "label": f"{book.sheet} / {m.form}",
                    })
            elif str(raw.get("kind") or "") == "join":
                tgt = (raw.get("target") or {}).get("table")
                if tgt:
                    for side in ("left", "right"):
                        src = (raw.get(side) or {}).get("table")
                        if src:
                            edges.append({"from": src, "to": tgt, "kind": "join",
                                          "name": name, "label": ""})
            else:
                src = (raw.get("source") or {}).get("table")
                tgt = (raw.get("target") or {}).get("table")
                if src and tgt:
                    kind = ("aggregate" if str(raw.get("kind") or "") == "aggregate"
                            else ("mapping" if "fields" in raw else "sync"))
                    edges.append({"from": src, "to": tgt, "kind": kind,
                                  "name": name, "label": ""})
        except Exception:
            continue

    nodes = sorted({e["from"] for e in edges} | {e["to"] for e in edges})
    return {
        "nodes": [{"table": n,
                   "in": sum(1 for e in edges if e["to"] == n),
                   "out": sum(1 for e in edges if e["from"] == n)} for n in nodes],
        "edges": edges,
    }


def indicator_algorithms(jobs_dir: str) -> dict:
    """指标算法分析：规则表里每个指标字段的「匹配条件 → 取值列 → 目标列」。"""
    items: list[dict] = []
    jobs: list[str] = []
    for fn in sorted(os.listdir(jobs_dir)):
        if not fn.endswith(".yaml"):
            continue
        path = os.path.join(jobs_dir, fn)
        raw = _load(path)
        if str(raw.get("kind") or "") != "indicator":
            continue
        try:
            job = ind.load_indicator_job(path)
            book = ind.parse_rules(job.rules_file, job.rules_sheet)
        except Exception:
            continue
        jobs.append(job.name)
        for m in book.modules:
            for f in m.fields:
                items.append({
                    "job": job.name, "sheet": book.sheet, "form": m.form,
                    "source_table": job.source_table, "target_table": m.target_table,
                    "code": f.code, "name": f.name, "dtype": f.dtype,
                    "match_field": f.match_field, "match_value": f.match_value,
                    "value_col": f.value_col, "enabled": f.enabled,
                    "row_no": f.row_no, "note": f.note,
                })
    return {"jobs": jobs, "items": items}
