r"""建仓脚本：把采集目录 DOCX 转成 CREATE TABLE（PG / MySQL / SQLite）+ 溯源链路骨架。

用法
----
    # 只看解析结果，不写文件
    python tools/gen_warehouse.py --docx "D:\docs\hexin.docx" --dry-run

    # 生成 PG 建表语句与链路骨架（产物放仓库外）
    python tools/gen_warehouse.py --docx "D:\docs\hexin.docx" --dialect pg --schema ods ^
        --out D:\GitHub\sync-guard-data\warehouse_pg.sql ^
        --lineage-out D:\GitHub\sync-guard-data\lineages.yaml

产物默认写到仓库外（SYNCGUARD_HOME）：采集目录是内部规范，不进 Public 仓库。
退出码：0 成功，2 解析出问题（无表/无主键），3 文件或参数问题。
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from syncguard import spec  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="采集目录 DOCX -> 建表 DDL / 链路骨架")
    ap.add_argument("--docx", required=True, help="采集目录 .docx 路径")
    ap.add_argument("--dialect", default="pg", choices=["pg", "mysql", "sqlite"])
    ap.add_argument("--schema", default="ods", help="目标 schema（空串表示不带 schema）")
    ap.add_argument("--prefix", default="", help="表名前缀；表名已带该前缀时自动跳过")
    ap.add_argument("--out", help="DDL 输出文件；缺省打印到 stdout")
    ap.add_argument("--lineage-out", help="链路骨架 YAML 输出文件")
    ap.add_argument("--dry-run", action="store_true", help="只打印摘要，不写文件")
    args = ap.parse_args(argv)

    if not os.path.exists(args.docx):
        print(f"找不到文件：{args.docx}", file=sys.stderr)
        return 3
    try:
        cat = spec.parse_docx(args.docx)
    except Exception as e:                      # DOCX 损坏 / 不是 XML
        print(f"解析失败：{type(e).__name__}: {e}", file=sys.stderr)
        return 3

    if not cat.datasets:
        print("没有解析出任何数据集：请确认是采集目录 DOCX", file=sys.stderr)
        return 2
    no_pk = [d.table for d in cat.datasets if not d.pk_fields]
    print(f"数据集 {len(cat.datasets)} 个，字段 {sum(len(d.fields) for d in cat.datasets)} 个")
    if no_pk:
        print(f"警告：{len(no_pk)} 个数据集没有主键标记 -> {', '.join(no_pk[:5])}", file=sys.stderr)

    if args.dry_run:
        for d in cat.datasets:
            pk = ",".join(f.code for f in d.pk_fields) or "-"
            print(f"  {d.table:<40} {len(d.fields):>3} 列  PK={pk}")
        return 0 if not no_pk else 2

    ddl = spec.render_ddl(cat, args.dialect, args.schema, args.prefix)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(ddl)
        print(f"DDL 已写入 {args.out}")
    else:
        print(ddl)

    if args.lineage_out:
        import yaml
        os.makedirs(os.path.dirname(os.path.abspath(args.lineage_out)), exist_ok=True)
        with open(args.lineage_out, "w", encoding="utf-8") as f:
            yaml.safe_dump({"lineages": spec.lineages(cat, schema=args.schema, prefix=args.prefix)},
                           f, allow_unicode=True, sort_keys=False)
        print(f"链路骨架已写入 {args.lineage_out}（conn 仍是 TODO_conn，需手工填）")
    return 0 if not no_pk else 2


if __name__ == "__main__":
    raise SystemExit(main())
