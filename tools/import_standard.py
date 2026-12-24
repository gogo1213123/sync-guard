r"""标准码值导入器：把外部整理好的码表（CSV / TSV / Excel）灌进 std_code_item。

存在理由
--------
国家标准正文有版权、体量大（GB/T 14396 三万余条），不可能手敲进仓库，
也不该把全文塞进 GitHub。所以标准落地是这么一条链：

    标准原文(PDF) ──人工/AI 抽取──> 表格(CSV/XLSX) ──本脚本──> std_code_item ──> 码表校验

本脚本就是中间那个"桥"：负责校验数据、算出差异、按事务写入，
并且默认只增改不删除（删码值是危险动作，必须显式 --replace）。

用法
----
    # 先看看文件里有什么、跟库里差在哪（不写库）
    python tools/import_standard.py --job examples/jobs/outpatient_diag_pg.yaml ^
        --set VISIT_TYPE --file D:\data\visit_type.csv --dry-run

    # 确认无误后写入，并把核实状态改成已核实
    python tools/import_standard.py --job examples/jobs/outpatient_diag_pg.yaml ^
        --set VISIT_TYPE --file D:\data\visit_type.xlsx --verified 已核实 ^
        --note "按 WS/T 364-2023 第X部分 表Y 逐条核对"

    # 只看库里现在有什么
    python tools/import_standard.py --job examples/jobs/outpatient_diag_pg.yaml --set GENDER --list

文件格式
--------
表头三列（顺序随意，大小写不敏感）：code / name / note
也认中文表头：码值 / 名称 / 备注；note 可缺省。
没有表头时按 第1列=码值、第2列=名称、第3列=备注 处理。

退出码：0 成功（含 dry-run），2 数据有问题，3 库/配置问题。
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from syncguard import standards          # noqa: E402
from syncguard.config import ConfigError, load_job   # noqa: E402
from syncguard.db import Db              # noqa: E402

CODE_KEYS = {"code", "码值", "代码", "值", "value"}
NAME_KEYS = {"name", "名称", "中文名", "含义", "值含义"}
NOTE_KEYS = {"note", "备注", "说明", "remark", "comment"}


def _norm(h: str) -> str:
    return (h or "").strip().lower().lstrip("\ufeff")


def _read_csv(path: str) -> list[list[str]]:
    delim = "\t" if path.lower().endswith((".tsv", ".txt")) else ","
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            with io.open(path, "r", encoding=enc, newline="") as f:
                return [list(r) for r in csv.reader(f, delimiter=delim)]
        except UnicodeDecodeError:
            continue
    raise SystemExit(f"无法识别文件编码（试过 utf-8-sig / gbk）：{path}")


def _read_xlsx(path: str, sheet: str | None) -> list[list[str]]:
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise SystemExit("读 .xlsx 需要 openpyxl：pip install openpyxl（或把文件另存为 CSV）")
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb[wb.sheetnames[0]]
    rows = []
    for row in ws.iter_rows(values_only=True):
        rows.append(["" if v is None else str(v).strip() for v in row])
    wb.close()
    return rows


def load_rows(path: str, sheet: str | None = None) -> list[tuple[str, str, str | None]]:
    if not os.path.exists(path):
        raise SystemExit(f"文件不存在：{path}")
    raw = _read_xlsx(path, sheet) if path.lower().endswith((".xlsx", ".xlsm")) else _read_csv(path)
    raw = [r for r in raw if any((c or "").strip() for c in r)]
    if not raw:
        raise SystemExit("文件是空的")

    head = [_norm(h) for h in raw[0]]
    has_header = any(h in CODE_KEYS for h in head)
    if has_header:
        def idx(keys, default):
            for i, h in enumerate(head):
                if h in keys:
                    return i
            return default
        ci, ni, ti = idx(CODE_KEYS, 0), idx(NAME_KEYS, 1), idx(NOTE_KEYS, None)
        body = raw[1:]
    else:
        ci, ni, ti = 0, 1, 2
        body = raw

    out, seen, problems = [], {}, []
    for lineno, r in enumerate(body, start=2 if has_header else 1):
        def cell(i):
            return r[i].strip() if (i is not None and i < len(r)) else ""
        code, name = cell(ci), cell(ni)
        note = cell(ti) or None
        if not code and not name:
            continue
        if not code:
            problems.append(f"第{lineno}行：码值为空")
            continue
        if not name:
            problems.append(f"第{lineno}行：名称 '{code}' 为空")
            continue
        if code in seen:
            problems.append(f"第{lineno}行：码值 '{code}' 与第{seen[code]}行重复")
            continue
        seen[code] = lineno
        out.append((code, name, note))

    if problems:
        print("文件有问题，未做任何修改：")
        for p in problems:
            print("  " + p)
        raise SystemExit(2)
    return out


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="import_standard", description="标准码值导入器")
    ap.add_argument("--job", required=True, help="作业 YAML（只用来拿目标库连接串）")
    ap.add_argument("--set", required=True, dest="set_code", help="码表标识，如 VISIT_TYPE")
    ap.add_argument("--file", help="CSV / TSV / XLSX 路径")
    ap.add_argument("--sheet", help="xlsx 的工作表名，缺省取第一个")
    ap.add_argument("--dry-run", action="store_true", help="只算差异，不写库")
    ap.add_argument("--replace", action="store_true",
                    help="删除库里该码表下文件里没有的码值（默认不删）")
    ap.add_argument("--verified", help="同时把核实状态改成这个值，如 已核实")
    ap.add_argument("--note", help="同时更新码表的说明文字")
    ap.add_argument("--list", action="store_true", help="只列出库里现有码值")
    a = ap.parse_args(argv)

    try:
        cfg = load_job(a.job)
    except ConfigError as e:
        print(f"配置错误：{e}")
        return 3
    db = Db(cfg.target_dsn)
    standards.ensure_standards(db)

    srow = db.one("SELECT * FROM std_code_set WHERE set_code=?", (a.set_code,))
    if not srow:
        print(f"码表 {a.set_code} 不在 std_code_set 里。先执行：")
        print(f"  python main.py std --job {a.job} --do seed")
        return 3
    print(f"码表：{a.set_code} {srow['set_name']}  标准号={srow['standard_no']}  "
          f"当前状态={srow['verified']}")

    current = {r["code"]: r["name"] for r in
               db.rows("SELECT code, name FROM std_code_item WHERE set_code=? ORDER BY sort_no",
                       (a.set_code,))}

    if a.list or not a.file:
        if not a.list and not a.file:
            print("没给 --file 也没给 --list，只打印当前码值。")
        for code, name in current.items():
            print(f"  {code:<12}{name}")
        print(f"共 {len(current)} 条")
        return 0

    rows = load_rows(a.file, a.sheet)
    incoming = {c: n for c, n, _ in rows}
    added = [c for c in incoming if c not in current]
    updated = [c for c in incoming if c in current and current[c] != incoming[c]]
    unchanged = [c for c in incoming if c in current and current[c] == incoming[c]]
    extra = [c for c in current if c not in incoming]

    print(f"文件 {len(rows)} 行有效：新增 {len(added)} / 更新 {len(updated)} / "
          f"未变 {len(unchanged)} / 库中多余 {len(extra)}")
    for c in added[:10]:
        print(f"  + {c:<12}{incoming[c]}")
    for c in updated[:10]:
        print(f"  ~ {c:<12}{current[c]} -> {incoming[c]}")
    if extra:
        tail = "（会删除，--replace 已开启）" if a.replace else "（保留，加 --replace 才删）"
        print(f"  库中多余：{extra}{tail}")

    if a.dry_run:
        print("--dry-run：未写库。")
        return 0

    with db.transaction():
        for i, (code, name, note) in enumerate(rows):
            db.execute(
                "INSERT INTO std_code_item(set_code, code, name, sort_no, note) "
                "VALUES (?,?,?,?,?) ON CONFLICT (set_code, code) DO UPDATE SET "
                "name=excluded.name, sort_no=excluded.sort_no, note=excluded.note",
                (a.set_code, code, name, i, note))
        if a.replace and extra:
            for c in extra:
                db.execute("DELETE FROM std_code_item WHERE set_code=? AND code=?",
                           (a.set_code, c))
        if a.verified or a.note:
            db.execute(
                "UPDATE std_code_set SET verified=COALESCE(?, verified), "
                "note=COALESCE(?, note) WHERE set_code=?",
                (a.verified, a.note, a.set_code))

    print(f"已写入 {a.set_code}：{len(rows)} 条。")
    if a.verified:
        print(f"核实状态已改为「{a.verified}」，之后跑一次码表校验确认：")
        print(f"  python main.py std --job {a.job} --do check")
    print("提醒：AI/人工抽取的码值必须人工抽检后再改「已核实」——"
          "错一个码值，校验就会把不合规数据判成合规。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
