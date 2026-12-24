"""数据分层（架构图：数据服务 → 数据层 → 企业模型 → 信息子层）。

自顶向下（与架构图一致）：
    信息子层 → 企业模型 → 中度中间层 → 融合中间层 → 轻度中间层 → 存储层 → 接口层

来源：用户作业目录（SYNCGUARD_HOME/jobs）的 *.yaml ——
  - 作业写 `layer:` 标明把数据落到哪一层；不写时按类型兜底（同步/映射=存储层，指标=信息子层）
  - 接口层 = 所有作业的 source.table（源表）
不连库，纯配置推导。
"""
from __future__ import annotations

import os

import yaml

from syncguard import indicator as ind

# 自顶向下（与架构图一致）：信息子层在最上，接口层在最下
LAYERS = [
    ("信息子层", "指标库 / 数据模型库（指标开发的 crf_* 表）"),
    ("企业模型", "主题聚合模型（患者 / 就诊 / 诊断 汇总）"),
    ("中度中间层", "中度汇总"),
    ("融合中间层", "跨域融合"),
    ("轻度中间层", "轻度汇总"),
    ("存储层", "明细落地（dwd_*）"),
    ("接口层", "源系统原始数据（源表）"),
]
DEFAULT_LAYER = {"sync": "存储层", "mapping": "存储层", "indicator": "信息子层", "aggregate": "企业模型", "join": "融合中间层"}
KNOWN = {name for name, _ in LAYERS}


def _load(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


def collect(jobs_dir: str) -> dict:
    buckets = {name: {"layer": name, "desc": desc, "tables": [], "jobs": []}
               for name, desc in LAYERS}

    def add_table(layer: str, tbl: str):
        if tbl and tbl not in buckets[layer]["tables"]:
            buckets[layer]["tables"].append(tbl)

    def add_job(layer: str, name: str):
        if name not in buckets[layer]["jobs"]:
            buckets[layer]["jobs"].append(name)

    for fn in sorted(os.listdir(jobs_dir)):
        if not fn.endswith(".yaml"):
            continue
        path = os.path.join(jobs_dir, fn)
        raw = _load(path)
        name = str(raw.get("name") or os.path.splitext(fn)[0])
        is_ind = str(raw.get("kind") or "") == "indicator"
        is_agg = str(raw.get("kind") or "") == "aggregate"
        is_join = str(raw.get("kind") or "") == "join"
        kind = ("indicator" if is_ind else "aggregate" if is_agg else
                ("join" if is_join else ("mapping" if "fields" in raw else "sync")))
        src_tbl = (raw.get("source") or {}).get("table")
        if src_tbl and not is_agg and not is_join:
            add_table("接口层", src_tbl)                    # 接口层 = 同步/映射作业的源表（聚合的源是存储层）

        layer = str(raw.get("layer") or DEFAULT_LAYER.get(kind, "存储层"))
        if layer not in KNOWN:
            layer = "存储层"
        if is_ind:
            try:
                job = ind.load_indicator_job(path)
                book = ind.parse_rules(job.rules_file, job.rules_sheet)
                for m in book.modules:
                    add_table(layer, m.target_table)
                add_job(layer, name)
            except Exception:
                continue
        else:
            tgt_tbl = (raw.get("target") or {}).get("table")
            if tgt_tbl:
                add_table(layer, tgt_tbl)
                add_job(layer, name)

    layers = [buckets[name] for name, _ in LAYERS]
    return {"layers": layers,
            "summary": {"layers": len(layers),
                        "tables": sum(len(x["tables"]) for x in layers)}}
