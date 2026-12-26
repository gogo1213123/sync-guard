"""命令行入口。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import yaml

from syncguard import control, dbprobe, engine
from syncguard import preflight as pf
from syncguard import auth
from syncguard import connstore as cs
from syncguard import dialect as dg
from syncguard import mapping as mp
from syncguard import metrics as mx
from syncguard import quality
from syncguard import standards
from syncguard import reconcile as rc
from syncguard.config import ConfigError, load_job
from syncguard.db import Db
from syncguard.schema import apply_comments, source_comment_map, target_comment_map
from syncguard.simulator import generate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _checks(checks: list[dict]) -> list[str]:
    return [f"  [{c['level']:<4}] {c['code']:<7} {c['message']}" for c in checks]


def _job_kind(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return (yaml.safe_load(f) or {}).get("kind") or "sync"
    except Exception:
        return "sync"


def cmd_init(a):
    if _job_kind(a.job) == "indicator":
        from syncguard import indicator as ind
        job = ind.load_indicator_job(a.job)
        tgt = Db(job.target_dsn)
        control.ensure_control(tgt)
        tgt.close()
        print(f"已初始化指标作业控制面（ctl_indicator）：{job.target_dsn}")
        return 0
    cfg = load_job(a.job)
    engine.init_all(cfg, force=a.force)
    print(f"已初始化：")
    print(f"  源端 {cfg.source_dsn} / {cfg.source_table}")
    print(f"  目标端 {cfg.target_dsn} / {cfg.target_table}")
    return 0


def cmd_gen(a):
    if _job_kind(a.job) == "indicator":
        from syncguard import indicator as ind
        from syncguard.simulator import generate_lab_report
        job = ind.load_indicator_job(a.job)
        src = Db(job.source_dsn)
        if not a.append:
            try:
                src.execute(f"DELETE FROM {job.source_table}")
            except Exception:
                pass
        n = generate_lab_report(src, job.source_table, a.rows, a.seed)
        src.close()
        print(f"已生成 {n} 行检验报告模拟数据 -> {job.source_table}")
        return 0
    cfg = load_job(a.job)
    src = Db(cfg.source_dsn)
    if not a.append:
        try:
            src.execute(f"DELETE FROM {cfg.source_table}")
        except Exception:
            pass  # 表还不存在
    n = generate(src, cfg.source_table, a.rows, a.seed, dirty=a.dirty)
    print(f"已生成 {n} 行模拟数据 -> {cfg.source_table}")
    if a.dirty > 0:
        print(f"  其中约 {a.dirty * 100:.0f}% 的行注入了非国标码值（性别/行政区划），用于验证码表校验")
    return 0


def cmd_preflight(a):
    cfg = load_job(a.job)
    checks = pf.preflight(cfg)
    print(f"预检：{cfg.name}")
    for line in _checks(checks):
        print(line)
    fails = [c for c in checks if c["level"] == "FAIL"]
    print("结论：" + ("不通过，禁止跑批" if fails else "通过"))
    return 2 if fails else 0


def cmd_run(a):
    cfg = load_job(a.job)
    fault = None if a.fault in (None, "", "none") else a.fault
    workers = max(1, int(getattr(a, "workers", 1) or 1))
    try:
        if workers > 1:
            if fault:
                print("[提示] 多进程模式不支持故障注入，--fault 已忽略")
            stats = engine.run_parallel(cfg, workers=workers, batch_id=a.batch)
        else:
            stats = engine.run(cfg, batch_id=a.batch, fault=fault, fault_shard=a.fault_shard)
    except engine.EmptySource as e:
        print(f"[熔断] {e}")
        return 5
    except engine.InjectedCrash as e:
        print(f"[崩溃] {e}")
        return 3
    print("统计：" + json.dumps(stats, ensure_ascii=False))
    return 0


def cmd_status(a):
    cfg = load_job(a.job)
    tgt = Db(cfg.target_dsn)
    control.ensure_control(tgt)
    b = control.get_batch(tgt, a.batch) if a.batch else control.latest_batch(tgt, cfg.name)
    if not b:
        print("没有批次记录")
        return 1
    print(f"批次 {b['batch_id']}  状态={b['status']}  开始={b['started_at']}  结束={b['finished_at'] or '-'}")
    print(f"{'分片':<5}{'区间':<20}{'状态':<16}{'读':>7}{'写':>7}")
    for s in control.list_shards(tgt, b["batch_id"]):
        print(f"{s['shard_no']:<5}{str(s['lo'])+'-'+str(s['hi']):<20}{s['status']:<16}"
              f"{s['rows_read']:>7}{s['rows_written']:>7}")
    sm = control.shard_summary(tgt, b["batch_id"])
    print("汇总：" + ", ".join(f"{k}={v}" for k, v in sm.items()))
    print(mx.summary_line(mx.batch_metrics(tgt, b["batch_id"])))
    aud = control.read_audit(tgt, b["batch_id"], limit=8)
    if aud:
        print("最近事件：")
        for ev in reversed(aud):
            print(f"  {ev['ts']}  {ev['event']:<22} {ev['detail'] or ''}")
    return 0


def cmd_reconcile(a):
    cfg = load_job(a.job)
    res = rc.reconcile(cfg, batch_id=a.batch)
    for line in rc.report_lines(res):
        print(line)
    print(f"报告：{os.path.join(cfg.run_dir, res['batch_id'], 'recon.json')}")
    return 0 if res["passed"] else 1


def cmd_rollback(a):
    cfg = load_job(a.job)
    res = engine.rollback(cfg, a.batch, dry_run=a.dry_run)
    verb = "将" if a.dry_run else "已"
    print(f"{verb}删除 {res['deleted']} 行，{verb}还原 {res['restored']} 行，"
          f"冲突跳过 {res['conflicts']} 行（批次 {a.batch}）")
    return 0


def cmd_comment(a):
    cfg = load_job(a.job)
    src, tgt = Db(cfg.source_dsn), Db(cfg.target_dsn)
    n = apply_comments(src, source_comment_map(cfg)) + apply_comments(tgt, target_comment_map(cfg))
    print(f"已写入 {n} 条注释（表 + 字段）")
    return 0


def _ask_password():
    import getpass
    p1 = getpass.getpass("输入新密码（至少 6 位）：")
    p2 = getpass.getpass("再输一次：")
    if p1 != p2:
        raise auth.AuthError("两次输入不一致")
    return p1


def cmd_user(a):
    try:
        if a.user_cmd == "list":
            users = auth.list_users()
            if not users:
                print("还没有账号。先跑 syncguard user init 生成管理员")
                return 0
            print(f"{'用户名':<16}{'角色':<10}{'状态':<6}创建时间")
            for u in users:
                print(f"{u['username']:<16}{u['role']:<10}{'启用' if u['active'] else '停用':<6}{u['created_at']}")
            print(f"\n账号文件：{auth.users_path()}")
            return 0

        if a.user_cmd == "init":
            pwd = auth.ensure_bootstrap()
            if pwd:
                print("已创建管理员账号 admin，初始密码（只显示这一次）：")
                print(f"    {pwd}")
                print("请立即改掉：syncguard user passwd --name admin")
            else:
                print("已存在账号，未创建")
            return 0

        if a.user_cmd == "add":
            pwd = a.password or _ask_password()
            auth.create_user(a.name, pwd, a.role)
            print(f"已创建账号 {a.name}（角色 {a.role}）")
            return 0

        if a.user_cmd == "passwd":
            pwd = a.password or _ask_password()
            auth.set_password(a.name, pwd)
            print(f"已重置 {a.name} 的密码")
            return 0

        if a.user_cmd == "disable":
            auth.set_active(a.name, False)
            print(f"已停用 {a.name}")
            return 0

        if a.user_cmd == "enable":
            auth.set_active(a.name, True)
            print(f"已启用 {a.name}")
            return 0

        print(f"未知子命令：{a.user_cmd}")
        return 2
    except auth.AuthError as e:
        print(f"失败：{e}")
        return 3

def cmd_conn(a):
    from urllib.parse import urlsplit

    try:
        if a.conn_cmd == "list":
            profs = cs.all_profiles()
            if a.json:
                print(json.dumps([{"name": p.name, "dialect": p.dialect.name,
                                   "dsn": dg.mask_dsn(p.dsn), "note": p.note,
                                   "store": p.store} for p in profs],
                                 ensure_ascii=False, indent=2))
                return 0
            if not profs:
                print("还没有连接档案。加一个：")
                print("  syncguard conn add --name pg_local --dsn postgresql://user@127.0.0.1:5432/db")
                return 0
            print(f"{'名称':<18}{'方言':<11}{'来源':<7}DSN")
            for p in profs:
                print(f"{p.name:<18}{p.dialect.name:<11}{p.store:<7}{dg.mask_dsn(p.dsn)}")
                if p.note:
                    print(f"{'':<36}{p.note}")
            return 0

        if a.conn_cmd == "add":
            p = cs.add(a.name, a.dsn, a.note, a.store, a.force)
            print(f"已保存连接 {p.name}（{p.dialect.display}，store={p.store}）")
            print(f"  文件：{cs.store_path(p.store)}")
            print(f"  DSN ：{dg.mask_dsn(p.dsn)}")
            print("  提示：密码没有保存，连接时当场输入")
            if p.store == "repo":
                print("  [注意] 这是仓库内的档案，只能放 demo 连接")
            return 0

        if a.conn_cmd == "rm":
            p = cs.remove(a.name, a.store)
            print(f"已删除连接 {p.name}（store={p.store}）")
            return 0

        if a.conn_cmd == "test":
            p = cs.find(a.name)
            print(f"连接     : {p.name}（{p.dialect.display}，store={p.store}）")
            print(f"DSN      : {dg.mask_dsn(p.dsn)}")
            dsn = p.dsn
            needs_pw = urlsplit(dsn).password is None
            if needs_pw and not a.no_prompt and sys.stdin.isatty():
                import getpass
                pw = getpass.getpass(f"请输入 {p.name} 的密码（不落盘，直接回车=用环境变量/免密）：")
                if pw:
                    dsn = cs.with_password(dsn, pw)
            elif needs_pw and not a.no_prompt:
                print("（当前不是交互终端，跳过密码提示，按环境变量/PGPASSWORD 尝试）")
            info = dg.probe(dsn)
            print(f"服务端版本: {info['server_version']}")
            if info["match"]:
                print("结论     : 连接可用，方言一致")
                return 0
            print(f"结论     : 方言不一致（声明 {info['declared']}，实际 {info['family']}）")
            return 4

        print(f"未知子命令：{a.conn_cmd}")
        return 2
    except (cs.ConnError, dg.DialectError) as e:
        print(f"失败：{e}")
        return 3
    except Exception as e:
        print(f"失败：{type(e).__name__}: {e}")
        return 3

def cmd_spec(a):
    """采集目录（两份 Word）→ 标准表目录 SYNCGUARD_HOME/std_tables.json。"""
    from syncguard import stdtables as st

    if a.do == "import":
        if not a.file:
            print("请用 --file 指定 DOCX 或文本导出（可重复）："
                  "python -m syncguard spec --do import --file 核心数据集.docx --file 全民健康.txt")
            return 2
        doc = st.import_files(a.file)
        print(f"已导入 {len(doc['tables'])} 张标准表、"
              f"{sum(len(t['fields']) for t in doc['tables'])} 个字段 → {st.catalog_path()}")
        for s in doc["sources"]:
            print(f"  - {s['name']}（{s['file']}）：{s['tables']} 表 / {s['fields']} 字段")
        return 0

    if a.do == "show":
        t = st.get_table(a.table or "")
        if not t:
            print(f"找不到标准表：{a.table or '(未指定 --table)'}")
            return 1
        print(f"{t['table']}  {t.get('title', '')}  [{t.get('source', '')}]  主键：{', '.join(t.get('pk') or []) or '无'}")
        for i, f in enumerate(t.get("fields") or [], 1):
            mark = "PK" if f.get("pk") else ("必填" if f.get("required") else "    ")
            print(f"  {i:>3}  {f['code']:<32} {f.get('name', ''):<18} {f.get('pg_type', ''):<16} {mark}  {f.get('note', '')[:40]}")
        return 0

    doc = st.summarize()
    if not doc["items"]:
        print("还没有标准表目录：python -m syncguard spec --do import --file <docx|txt>")
        return 1
    print(f"导入时间：{doc['imported_at']}")
    for s in doc["sources"]:
        print(f"  · {s['name']}（{s['file']}）：{s['tables']} 表 / {s['fields']} 字段")
    print()
    for it in doc["items"]:
        print(f"  {it['table']:<40} {it['title']:<20} {it['field_count']:>3} 字段  主键 {', '.join(it['pk']) or '无'}")
    return 0


def cmd_map(a):
    try:
        spec = mp.load_mapping(a.job)
    except Exception as e:
        print(f"配置错误：{e}")
        return 2

    if a.do == "validate":
        checks = mp.validate(spec)
        for c in checks:
            print(f"  [{c['level']:<4}] {c['code']:<5} {c['message']}")
        fails = [c for c in checks if c["level"] == "FAIL"]
        print("结论：" + ("不通过" if fails else "通过"))
        return 2 if fails else 0

    if a.do == "ddl":
        stmts = spec.ddl()
        for s in stmts:
            print(s + ";")
        if a.apply:
            tgt = Db(spec.target_dsn)
            try:
                results = dbprobe.apply_ddl(tgt, stmts)
                dbprobe.raise_if_denied(results)
            finally:
                tgt.close()
            made = [r for r in results if r["status"] == "created"]
            kept = [r for r in results if r["status"] == "exists"]
            print(f"\nDDL 已处理 -> {spec.target_table}：新建 {len(made)} 条，已存在跳过 {len(kept)} 条")
        else:
            print("\n（只打印，未执行；加 --apply 才会建表）")
        return 0

    if a.do == "sync":
        fails = [c for c in mp.validate(spec) if c["level"] == "FAIL"]
        if fails:
            for c in fails:
                print(f"  [FAIL] {c['code']} {c['message']}")
            return 2
        cfg = spec.to_job()
        engine.init_all(cfg, create_source=False, force=a.reset)
        spec.miss.clear()
        stats = engine.run(cfg)
        print(f"同步完成：批次 {stats['batch_id']}，读 {stats['read']} 写 {stats['written']}")
        if spec.miss:
            print("码值未命中：" + "，".join(f"{k}={v} 行" for k, v in sorted(spec.miss.items())))
        else:
            print("码值未命中：0")
        res = rc.reconcile(cfg)
        for line in rc.report_lines(res):
            print(line)
        return 0 if res["passed"] else 1

    print(f"未知 --do：{a.do}")
    return 2

def cmd_indicator(a):
    from syncguard import indicator as ind
    job = ind.load_indicator_job(a.job)
    if a.do == "status":
        res = ind.list_modules(job)
        print(f"指标作业 {job.name} · 规则表 {os.path.basename(job.rules_file)}「{job.rules_sheet}」")
        print(f"{'表单':<10}{'状态':<12}{'字段':>4}{'装载行数':>10}  目标表")
        for it in res["items"]:
            rows = "-" if it["loaded_rows"] is None else str(it["loaded_rows"])
            print(f"{it['form']:<10}{it['status']:<12}{it['enabled_count']:>4}{rows:>10}  {it['target_table']}")
        return 0

    if a.do == "scan":
        res = ind.do_scan(job)
        print(f"已扫描规则表「{job.rules_sheet}」：{len(res['items'])} 个表单")
        for it in res["items"]:
            print(f"  {it['form']}  字段 {it['field_count']}（启用 {it['enabled_count']}，跳过 {it['skipped_count']}）  {it['status']}")
        return 0

    forms = ([a.form] if a.form
             else [m.form for m in ind.parse_rules(job.rules_file, job.rules_sheet).modules])
    rc = 0
    for form in forms:
        if a.do == "scaffold":
            r = ind.do_scaffold(job, form)
            print(f"[scaffold] {form} -> {r['artifacts']['dir']}")
            for k in ("probe", "extract", "plan"):
                print(f"    {r['artifacts'][k]}")
        elif a.do == "load":
            r = ind.do_load(job, form)
            print(f"[load] {form} -> {r['target_table']}：{r['rows']} 行")
        elif a.do == "verify":
            r = ind.do_verify(job, form)
            print(f"[verify] {form} -> {r['status']}（{r['rows']} 行）")
            for c in r["checks"]:
                print(f"    [{c['status']:<4}] {c['check']:<30} {c['detail']}")
            if not r["passed"]:
                rc = 1
    return rc


def cmd_schedule(a):
    from syncguard import scheduler as sch
    jobs_dir = os.path.join(ROOT, "jobs")
    try:
        if a.do == "list":
            rows = sch.list_schedules()
            if not rows:
                print("还没有调度。用法：syncguard schedule --do set --name outpatient_diag --cron '0 2 * * *'")
                return 0
            print(f"{'作业':<22}{'cron':<18}{'启用':<5}{'下次运行':<21}最近状态")
            for r in rows:
                print(f"{r['name']:<22}{r['cron']:<18}{'是' if r['enabled'] else '否':<5}"
                      f"{str(r['next_run_at'] or '-'):<21}{r['last_status'] or '-'}")
            return 0
        if a.do == "set":
            if not a.name or not a.cron:
                print("set 需要 --name 和 --cron")
                return 2
            r = sch.set_schedule(a.name, a.cron)
            print(f"已设置调度：{a.name}  cron={r['cron']}  下次 {r['next_run_at']}")
            return 0
        if a.do == "rm":
            ok = sch.remove_schedule(a.name or "")
            print("已删除调度" if ok else "没有这个调度")
            return 0 if ok else 1
        if a.do in ("enable", "disable"):
            r = sch.set_enabled(a.name or "", a.do == "enable")
            if not r:
                print("没有这个调度")
                return 1
            print(f"{a.name}: 已{a.do}")
            return 0
        if a.do == "run-due":
            ran = sch.run_due(jobs_dir)
            print(f"本次执行 {len(ran)} 个到期任务")
            for x in ran:
                print(f"  {x['name']:<22}{x['status']:<8}{x['batch_id']}  {x['message']}")
            return 0
    except sch.CronError as e:
        print(f"cron 错误：{e}")
        return 2
    return 2


def cmd_aggregate(a):
    from syncguard import aggregate as agg
    job = agg.load_aggregate_job(a.job)
    r = agg.run(job)
    print(f"聚合完成：{r['table']} <- {job.source_table}（{r['rows']} 行，层：{r['layer']}）")
    print(f"  SQL：{r['sql']}")
    return 0


def cmd_join(a):
    from syncguard import join as jn
    job = jn.load_join_job(a.job)
    r = jn.run(job)
    print(f"融合完成：{r['table']} <- {job.left.table} ⋈ {job.right.table}"
          f"（{r['rows']} 行，how={r['how']}，层：{r['layer']}）")
    return 0


def cmd_dialect(a):
    if a.list or not a.dsn:
        print(f"支持的 SQL 方言（{len(dg.ALL)} 种）：")
        for d in dg.ALL:
            print(f"  {d.name:<9} {d.display:<11} scheme={'/'.join(d.schemes):<24} "
                  f"驱动={d.driver or 'Python 内置'}")
            print(f"            能力: {', '.join(sorted(d.capabilities))}")
        if not a.dsn:
            print("\n传入 --dsn postgresql://user:***@host:5432/db 可探测具体连接")
        return 0

    print(f"DSN        : {dg.mask_dsn(a.dsn)}")
    d = dg.detect(a.dsn)
    print(f"声明方言   : {d.display} ({d.name})  占位符={d.placeholder}  标识符引号={d.quote}")
    print(f"声明能力   : {', '.join(sorted(d.capabilities))}")

    try:
        info = dg.probe(a.dsn)
    except dg.DialectError as e:
        print(f"探测失败   : {e}")
        return 3
    except Exception as e:                      # 连接失败等
        print(f"探测失败   : {type(e).__name__}: {e}")
        return 3

    print(f"服务端版本 : {info['server_version']}")
    if info["match"]:
        print("方言核对   : 一致")
        return 0
    print(f"方言核对   : 不一致（声明 {d.name}，实际 {info['family']}）")
    return 4

def cmd_quality(a):
    cfg = load_job(a.job)
    res = quality.check(cfg, batch_id=a.batch)
    for line in quality.report_lines(res):
        print(line)
    if res["passed"] is None:
        return 0
    return 0 if res["passed"] else 1

def cmd_std(a):
    cfg = load_job(a.job)
    tgt = Db(cfg.target_dsn)
    if a.do in ("seed", "all"):
        n = standards.seed_standards(tgt)
        print(f"码表已写入目标库：{len(standards.CODE_SETS)} 张码表 / {n} 条码值")
    if a.do in ("view", "all"):
        ok = standards.ensure_std_view(tgt, cfg.target_table, cfg.tech_columns)
        if ok:
            print(f"标准视图已创建：{standards.STD_VIEW}")
    if a.do in ("check", "all"):
        rep = standards.check_report(tgt, cfg.target_table)
        for line in standards.report_lines(rep):
            print(line)
        return 0 if rep["fail"] == 0 else 1
    return 0


def cmd_demo(a):
    cfg = load_job(a.job)
    print("=" * 68)
    print("演示：崩溃 → 恢复 → 对账 → 篡改被抓住 → 按批次回滚")
    print("=" * 68)

    engine.init_all(cfg, force=True)
    src = Db(cfg.source_dsn)
    n = generate(src, cfg.source_table, a.rows, 42)
    print(f"\n① 生成模拟数据 {n} 行，切分 {max(1, (n + cfg.shard_size - 1)//cfg.shard_size)} 个分片")
    checks = pf.preflight(cfg)
    print("   预检：" + "; ".join(f"{c['code']}={c['level']}" for c in checks))

    print("\n② 跑到分片 3、数据事务提交后直接杀进程（模拟真实崩溃）")
    proc = subprocess.run(
        [sys.executable, "-m", "syncguard", "run", "--job", cfg.path,
         "--fault", "hard-exit", "--fault-shard", "3"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (proc.stdout or "").strip().splitlines():
        print("   " + line)
    tgt = Db(cfg.target_dsn)
    b = control.latest_batch(tgt, cfg.name)
    landed = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table} WHERE _batch_id=?", (b["batch_id"],))
    print(f"   子进程退出码={proc.returncode}（4=被强杀）  批次状态={b['status']}  已落库={landed} 行")
    for s in control.list_shards(tgt, b["batch_id"]):
        print(f"     分片{s['shard_no']:<2} {s['status']:<15} 写{s['rows_written']:>6}")

    print("\n③ 恢复：同一个批次号继续跑（检查点缺失的分片会被识别并清理残行）")
    proc = subprocess.run(
        [sys.executable, "-m", "syncguard", "run", "--job", cfg.path, "--batch", b["batch_id"]],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (proc.stdout or "").strip().splitlines():
        print("   " + line)
    total = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table} WHERE _batch_id=?", (b["batch_id"],))
    print(f"   恢复后本批行数={total}")

    print("\n④ 四层对账")
    res = rc.reconcile(cfg, batch_id=b["batch_id"])
    for line in rc.report_lines(res):
        print("   " + line)

    print("\n⑤ 人为删除 3 行后重新对账（模拟下游误操作/部分丢失）")
    victims = tgt.rows(
        f"SELECT {', '.join(cfg.key)} FROM {cfg.target_table} WHERE _batch_id=? LIMIT 3",
        (b["batch_id"],))
    cond = " AND ".join(f"{k}=?" for k in cfg.key)
    with tgt.transaction():
        for r in victims:
            tgt.execute(f"DELETE FROM {cfg.target_table} WHERE {cond} AND _batch_id=?",
                        [r[k] for k in cfg.key] + [b["batch_id"]])
    res2 = rc.reconcile(cfg, batch_id=b["batch_id"], write_report=False)
    for line in rc.report_lines(res2):
        print("   " + line)

    print("\n⑥ 按批次回滚")
    res = engine.rollback(cfg, b["batch_id"])
    left = tgt.scalar(f"SELECT COUNT(*) FROM {cfg.target_table}")
    print(f"   删除 {res['deleted']} 行，还原 {res['restored']} 行，"
          f"冲突跳过 {res['conflicts']} 行，目标表剩余 {left} 行")
    print("\n演示结束。")
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="syncguard", description="医疗数据同步可靠性保障平台（演示版）")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--job", required=True, help="作业配置 YAML 路径")

    sp = sub.add_parser("init", help="建表（目标端 + 控制面）")
    common(sp); sp.add_argument("--force", action="store_true", help="删表重建")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("gen", help="生成模拟数据到源端")
    common(sp); sp.add_argument("--rows", type=int, default=30000)
    sp.add_argument("--seed", type=int, default=42)
    sp.add_argument("--append", action="store_true", help="保留源端已有数据")
    sp.add_argument("--dirty", type=float, default=0.01,
                    help="注入非国标码值的比例，默认 0.01；传 0 生成全合规数据")
    sp.set_defaults(func=cmd_gen)

    sp = sub.add_parser("preflight", help="跑批前预检")
    common(sp); sp.set_defaults(func=cmd_preflight)

    sp = sub.add_parser("run", help="执行同步")
    common(sp)
    sp.add_argument("--batch", help="恢复指定批次（缺省=新建批次）")
    sp.add_argument("--fault", choices=["none", "hard-exit", "crash"], default="none")
    sp.add_argument("--fault-shard", type=int, default=3)
    sp.add_argument("--workers", type=int, default=1,
                    help="并发进程数，>1 时按 ctl_shard 抢占分片")
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("status", help="查看批次与分片状态")
    common(sp); sp.add_argument("--batch")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("reconcile", help="四层对账")
    common(sp); sp.add_argument("--batch")
    sp.set_defaults(func=cmd_reconcile)

    sp = sub.add_parser("rollback", help="按批次回滚")
    common(sp); sp.add_argument("--batch", required=True)
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(func=cmd_rollback)

    sp = sub.add_parser("std", help="数据标准：写入国标码表 / 建标准视图 / 码表校验")
    common(sp)
    sp.add_argument("--do", choices=["seed", "view", "check", "all"], default="all",
                    help="seed=写入码表 / view=建标准化视图 / check=码表校验 / all=全部")
    sp.set_defaults(func=cmd_std)

    sp = sub.add_parser("user", help="账号管理（管理员建号，不开放注册）")
    sub3 = sp.add_subparsers(dest="user_cmd", required=True)
    p3 = sub3.add_parser("init", help="首次创建管理员 admin（随机初始密码）")
    p3.set_defaults(func=cmd_user)
    p3 = sub3.add_parser("list", help="列出账号")
    p3.set_defaults(func=cmd_user)
    p3 = sub3.add_parser("add", help="新建账号")
    p3.add_argument("--name", required=True)
    p3.add_argument("--role", choices=["viewer", "operator", "admin"], default="viewer")
    p3.add_argument("--password", default=None, help="不传则交互输入（推荐）")
    p3.set_defaults(func=cmd_user)
    p3 = sub3.add_parser("passwd", help="重置密码")
    p3.add_argument("--name", required=True)
    p3.add_argument("--password", default=None)
    p3.set_defaults(func=cmd_user)
    p3 = sub3.add_parser("disable", help="停用账号")
    p3.add_argument("--name", required=True)
    p3.set_defaults(func=cmd_user)
    p3 = sub3.add_parser("enable", help="启用账号")
    p3.add_argument("--name", required=True)
    p3.set_defaults(func=cmd_user)

    sp = sub.add_parser("conn", help="连接档案管理（密码不落盘，连接时输入）")
    sub2 = sp.add_subparsers(dest="conn_cmd", required=True)

    p2 = sub2.add_parser("add", help="新增连接档案")
    p2.add_argument("--name", required=True)
    p2.add_argument("--dsn", required=True, help="不能带密码，形如 postgresql://user@host:5432/db")
    p2.add_argument("--note", default="")
    p2.add_argument("--store", choices=["local", "repo"], default="local",
                    help="local=仓库外（真实连接）；repo=仓库内（只放 demo）")
    p2.add_argument("--force", action="store_true", help="同名时覆盖")
    p2.set_defaults(func=cmd_conn)

    p2 = sub2.add_parser("list", help="列出连接档案")
    p2.add_argument("--json", action="store_true")
    p2.set_defaults(func=cmd_conn)

    p2 = sub2.add_parser("test", help="测试连接（会提示输入密码）")
    p2.add_argument("name")
    p2.add_argument("--no-prompt", action="store_true", help="不提示密码，只靠环境变量")
    p2.set_defaults(func=cmd_conn)

    p2 = sub2.add_parser("rm", help="删除连接档案")
    p2.add_argument("name")
    p2.add_argument("--store", choices=["local", "repo"], default=None)
    p2.set_defaults(func=cmd_conn)

    sp = sub.add_parser("map", help="字段映射 + 码值映射（validate / ddl / sync）")
    common(sp)
    sp.add_argument("--do", choices=["validate", "ddl", "sync"], default="validate")
    sp.add_argument("--apply", action="store_true", help="ddl 时真正执行建表")
    sp.add_argument("--reset", action="store_true", help="sync 前先删掉目标表重建")
    sp.set_defaults(func=cmd_map)

    sp = sub.add_parser("spec", help="采集目录 Word 文档 → 标准表目录（std_tables.json，供字段映射设计器选目标字段）")
    sp.add_argument("--do", choices=["import", "list", "show"], default="list")
    sp.add_argument("--file", action="append", default=[], help="DOCX 或其文本导出 txt（可重复传）")
    sp.add_argument("--table", help="show 时的标准表名（如 t_patient / ods_outpatient_info）")
    sp.set_defaults(func=cmd_spec)

    sp = sub.add_parser("indicator", help="指标开发（规则表 → 模块 → 三件套 → 装载 → 校验）")
    common(sp)
    sp.add_argument("--do", choices=["scan", "scaffold", "load", "verify", "status"], default="status")
    sp.add_argument("--form", help="只处理某个表单；缺省=全部")
    sp.set_defaults(func=cmd_indicator)

    sp = sub.add_parser("schedule", help="ETL 调度：按 cron 定时运行作业")
    sp.add_argument("--do", choices=["list", "set", "rm", "enable", "disable", "run-due"], default="list")
    sp.add_argument("--name", help="作业名（用户作业目录 SYNCGUARD_HOME/jobs 下的文件名）")
    sp.add_argument("--cron", help="5 段 cron，例：0 2 * * *")
    sp.set_defaults(func=cmd_schedule)

    sp = sub.add_parser("aggregate", help="企业模型：主题聚合（group_by + count/sum/avg/min/max）")
    common(sp); sp.set_defaults(func=cmd_aggregate)

    sp = sub.add_parser("join", help="融合中间层：两表等值关联成宽表（left/right + on + columns）")
    common(sp); sp.set_defaults(func=cmd_join)

    sp = sub.add_parser("dialect", help="SQL 方言判定与连通性探测")
    sp.add_argument("--dsn", help="要探测的连接串；不传则只列出支持的方言")
    sp.add_argument("--list", action="store_true", help="列出支持的方言")
    sp.set_defaults(func=cmd_dialect)

    sp = sub.add_parser("quality", help="数据质量规则检查（非空率 / 值域 / 范围 / 唯一）")
    common(sp); sp.add_argument("--batch", help="只检查该批次写入的行；缺省=整表口径")
    sp.set_defaults(func=cmd_quality)

    sp = sub.add_parser("comment", help="给所有表和字段写注释（仅 PostgreSQL）")
    common(sp); sp.set_defaults(func=cmd_comment)

    sp = sub.add_parser("demo", help="端到端演示")
    common(sp); sp.add_argument("--rows", type=int, default=30000)
    sp.set_defaults(func=cmd_demo)
    return p


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"配置错误：{e}")
        return 2
    except dbprobe.DdlPermissionError as e:
        print(f"数据库权限不足：{e}")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())