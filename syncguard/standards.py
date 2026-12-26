"""数据标准（码表）：全部对齐国家标准 / 卫生行业标准。

三条硬规则
----------
1. 每个码值必须能追溯到标准号，不允许"凭经验"编。
2. 核实不到标准原文的，verified 写「待核对」；校验时只统计不判定（WARN），
   绝不拿没核实过的码表去卡数据。
3. 国标全文体量大且有版权（如 GB/T 14396 三万余条），仓库里只保留结构与
   演示需要的条目，生产环境按标准全文导入。

关于"全部使用国标"这句话，必须拆开看：
医院数据里只有一部分字段存在全国统一码（性别、行政区划、疾病诊断……），
另一部分从来就没有国标——院内科室编码、就诊流水号、医生工号，只能是院内字典。
硬给它们套一个"国标"，就是在文档里造假。所以本模块把两类分开登记，
见 FIELD_STANDARDS：有标准的写标准号，没标准的写"院内字典"并说明原因。
"""
from __future__ import annotations

from syncguard import dbprobe
from syncguard.db import Db

# ---------------------------------------------------------------
# 1. 码表登记表结构
# ---------------------------------------------------------------

DDL = [
    """CREATE TABLE IF NOT EXISTS std_code_set (
        set_code      TEXT PRIMARY KEY,
        set_name      TEXT NOT NULL,
        standard_no   TEXT NOT NULL,
        standard_name TEXT,
        standard_kind TEXT,
        version       TEXT,
        source_url    TEXT,
        verified      TEXT NOT NULL,
        note          TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS std_code_item (
        set_code   TEXT NOT NULL,
        code       TEXT NOT NULL,
        name       TEXT NOT NULL,
        sort_no    INTEGER DEFAULT 0,
        note       TEXT,
        PRIMARY KEY (set_code, code)
    )""",
]

# 索引单独处理：PG 的 CREATE INDEX IF NOT EXISTS 在索引已存在时仍会检查表属主，
# 非属主账号会收到 42501；已存在就跳过，不存在时才真正创建。
INDEXES = [
    ("ix_std_item_set", "CREATE INDEX IF NOT EXISTS ix_std_item_set ON std_code_item(set_code, sort_no)"),
]

SET_COMMENTS = {
    "std_code_set": "数据标准登记表：每张码表一行，记录标准号、标准性质、版本、来源与核实状态",
    "std_code_item": "数据标准码值表：每个码值必须能追溯到 std_code_set 里的标准号",
}

COL_COMMENTS = {
    "std_code_set": {
        "set_code": "码表标识，如 GENDER / VISIT_TYPE / DIAG_ICD10 / REGION",
        "set_name": "码表中文名",
        "standard_no": "标准号，例如 GB/T 2261.1-2003；院内字典填「院内字典（无国标）」",
        "standard_name": "标准全称",
        "standard_kind": "标准性质：国家标准 / 卫生行业标准 / 院内字典",
        "version": "标准发布年份或版本号",
        "source_url": "标准发布或查询地址（国家标准全文公开系统 / 国家卫健委）",
        "verified": "核实状态：已核实 / 已核实（标准号） / 待核对",
        "note": "补充说明，例如是否只收录示例条目、与临床版的差异",
    },
    "std_code_item": {
        "set_code": "所属码表标识，关联 std_code_set.set_code",
        "code": "码值，严格按标准原文，不做本地改造",
        "name": "码值对应的标准名称",
        "sort_no": "显示顺序",
        "note": "该码值的备注，例如是否为扩展码、是否为占位",
    },
}

# ---------------------------------------------------------------
# 2. 码表内容
# ---------------------------------------------------------------

CODE_SETS = [
    {
        "set_code": "GENDER",
        "set_name": "性别",
        "standard_no": "GB/T 2261.1-2003",
        "standard_name": "个人基本信息分类与代码 第1部分：人的性别代码",
        "standard_kind": "国家标准",
        "version": "2003",
        "source_url": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=0FC942D542BC6EE3C707B2647EF81CD8",
        "verified": "已核实",
        "note": "现行有效，全量 4 条。部分老系统自造的 3=未说明 不是本标准码值，属脏码。",
        "items": [
            ("0", "未知的性别", "标准原文：未知的性别"),
            ("1", "男性", None),
            ("2", "女性", None),
            ("9", "未说明的性别", None),
        ],
    },
    {
        "set_code": "VISIT_TYPE",
        "set_name": "就诊类型",
        "standard_no": "WS/T 364-2023",
        "standard_name": "卫生健康信息数据元值域代码",
        "standard_kind": "卫生行业标准",
        "version": "2023",
        "source_url": "https://www.nhc.gov.cn/",
        "verified": "待核对",
        "note": "标准号已确认存在；就诊类型所在分册的码值本仓库未取得正式文本，"
                "当前 1/2/3 为占位。落地前必须按标准原文逐条核对，核对后把 verified 改为「已核实」。",
        "items": [
            ("1", "门诊", "占位码值，待核对"),
            ("2", "急诊", "占位码值，待核对"),
            ("3", "住院", "占位码值，待核对"),
        ],
    },
    {
        "set_code": "DIAG_ICD10",
        "set_name": "疾病诊断",
        "standard_no": "GB/T 14396-2016",
        "standard_name": "疾病分类与代码",
        "standard_kind": "国家标准",
        "version": "2016",
        "source_url": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=8127A7785CA677952F9DA062463CBC41",
        "verified": "已核实（标准号）",
        "note": "只收录演示数据用到的示例条目；完整码表 3 万余条，按标准全文导入。"
                "注意：医院病案首页普遍使用「国家临床版 ICD-10」（含 6 位扩展码），"
                "与 GB/T 14396 的编码粒度不完全一致，落地前必须先确认院内病案系统用的是哪一版。",
        "items": [
            ("A09.900", "感染性腹泻", None),
            ("C34.900", "肺恶性肿瘤", None),
            ("E11.900", "2型糖尿病", None),
            ("H25.900", "老年性白内障", None),
            ("I10.x00", "高血压病", None),
            ("I63.900", "脑梗死", None),
            ("J18.900", "肺炎", None),
            ("K29.500", "慢性胃炎", None),
            ("N18.500", "慢性肾脏病5期", None),
            ("O80.000", "顺产", None),
            ("S72.001", "股骨颈骨折", None),
        ],
    },
    {
        "set_code": "REGION",
        "set_name": "行政区划",
        "standard_no": "GB/T 2260",
        "standard_name": "中华人民共和国行政区划代码",
        "standard_kind": "国家标准",
        "version": "2007（民政部每年发布最新区划代码）",
        "source_url": "https://openstd.samr.gov.cn/bzgk/std/",
        "verified": "已核实（标准号）",
        "note": "6 位数字，全量约 3000+ 条，按需导入；本仓库只放广东省内的示例。"
                "行政区划代码不等于机构编码：同一法人的多个院区共用统一社会信用代码，不共用区划码。",
        "items": [
            ("440000", "广东省", "省级"),
            ("440100", "广州市", "地市级"),
            ("440300", "深圳市", "地市级"),
            ("440104", "越秀区", "区县级示例"),
            ("440106", "天河区", "区县级示例"),
            ("440305", "南山区", "区县级示例"),
        ],
    },
]

# ---------------------------------------------------------------
# 3. 字段 → 标准 对照表
#    这是本模块最重要的东西：把"哪些字段有国标、哪些没有"写死成代码，
#    页面和 CLI 都读这一份，不允许两处口径。
# ---------------------------------------------------------------

FIELD_STANDARDS = [
    {"column": "row_id", "label": "行号", "kind": "本地技术列", "standard_no": None,
     "set_code": None, "note": "仅用于分片切分，无业务含义"},
    {"column": "visit_id", "label": "就诊流水号", "kind": "院内标识", "standard_no": None,
     "set_code": None, "note": "由院内 HIS 生成，全国没有统一的就诊号编码规则"},
    {"column": "diag_seq", "label": "诊断序号", "kind": "本地技术列", "standard_no": None,
     "set_code": None, "note": "同一次就诊内的第几条诊断"},
    {"column": "patient_key", "label": "患者标识", "kind": "院内标识", "standard_no": None,
     "set_code": None, "note": "本项目为匿名哈希键；真实环境对应院内主索引 EMPI"},
    {"column": "dept_code", "label": "科室编码", "kind": "院内字典", "standard_no": None,
     "set_code": None,
     "note": "国标里没有「科室编码」。最接近的官方口径是《医疗机构诊疗科目名录》，"
             "与院内科室不是一一对应，必须做院内映射后才谈标准化"},
    {"column": "diag_code", "label": "诊断编码", "kind": "国家标准", "standard_no": "GB/T 14396-2016",
     "set_code": "DIAG_ICD10", "note": "注意国家临床版扩展码与国标粒度的差异"},
    {"column": "diag_name", "label": "诊断名称", "kind": "国家标准", "standard_no": "GB/T 14396-2016",
     "set_code": "DIAG_ICD10", "code_column": "diag_code", "match_on": "name",
     "note": "名称必须随 diag_code 取，不允许自由填写"},
    {"column": "visit_time", "label": "就诊时间", "kind": "格式标准", "standard_no": "GB/T 7408-2005",
     "set_code": None, "note": "日期时间表示法，本项目存 YYYY-MM-DD hh:mm:ss（无时区墙上时间）"},
    {"column": "doctor_hash", "label": "医生标识", "kind": "院内标识", "standard_no": None,
     "set_code": None, "note": "医生工号属院内人员字典，无国标"},
    {"column": "amount", "label": "金额", "kind": "格式标准", "standard_no": "GB/T 12406-2008",
     "set_code": None, "note": "表示货币的代码，本项目币种固定 CNY；金额本身无码表"},
    {"column": "gender", "label": "性别", "kind": "国家标准", "standard_no": "GB/T 2261.1-2003",
     "set_code": "GENDER", "note": "0 未知 / 1 男 / 2 女 / 9 未说明"},
    {"column": "visit_type", "label": "就诊类型", "kind": "卫生行业标准", "standard_no": "WS/T 364-2023",
     "set_code": "VISIT_TYPE", "note": "标准号已确认，码值待核对，校验时只统计不判定"},
    {"column": "region_code", "label": "行政区划", "kind": "国家标准", "standard_no": "GB/T 2260",
     "set_code": "REGION", "note": "6 位区划码，到区县级"},
]


def coverage() -> dict:
    """字段标准覆盖率：只有带码表/格式标准的字段才算"有标准"。"""
    total = len(FIELD_STANDARDS)
    code_std = [f for f in FIELD_STANDARDS if f["set_code"]]
    any_std = [f for f in FIELD_STANDARDS if f["standard_no"]]
    local = [f for f in FIELD_STANDARDS if not f["standard_no"]]
    return {
        "total": total,
        "with_code_set": len(code_std),
        "with_standard": len(any_std),
        "local": len(local),
        "pct": round(len(any_std) / total * 100) if total else 0,
    }


# ---------------------------------------------------------------
# 4. 建表 / 写字 / 注释
# ---------------------------------------------------------------

# 码表表结构的后续增列：CREATE TABLE IF NOT EXISTS 不会给老表加列，
# 所以升级动作要单独写出来（线上跑过的库不能靠 drop 重建）。
COLUMN_MIGRATIONS = {
    "std_code_set": [("standard_kind", "TEXT")],
}


def _column_exists_pg(db: Db, table: str, column: str) -> bool:
    return bool(db.scalar(
        "SELECT 1 FROM pg_attribute "
        "WHERE attrelid = to_regclass(?) AND attname = ? "
        "AND attnum > 0 AND NOT attisdropped LIMIT 1",
        (table, column)))


def _ensure_column(db: Db, table: str, column: str, decl: str) -> bool:
    if db.kind == "postgres":
        # 先查列是否存在：控制表可能由 DBA 预建，属主不是应用账号；
        # 此时对已存在的列执行 ALTER TABLE 仍会被 PG 拒绝（42501）。
        if _column_exists_pg(db, table, column):
            return False
        try:
            db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {decl}")
        except Exception as e:
            if getattr(e, "pgcode", None) != "42501":
                raise
            info = dbprobe.relation(db, table) or {}
            raise dbprobe.DdlPermissionError(
                f"表 {table} 缺列 {column}，但属主是 {info.get('owner') or '?'}，"
                f"当前账号 {dbprobe.current_user(db)} 不是属主，加不了列。\n"
                f"  让属主执行：ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {decl}") from None
        return True
    have = [r["name"] for r in db.rows(f"PRAGMA table_info({table})")]
    if column in have:
        return False
    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    return True


def _relation_exists_pg(db: Db, name: str) -> bool:
    return bool(db.scalar("SELECT 1 FROM pg_class WHERE oid = to_regclass(?)", (name,)))


def ensure_standards(db: Db) -> None:
    dbprobe.raise_if_denied(dbprobe.apply_ddl(db, DDL))
    for index_name, stmt in INDEXES:
        if db.kind == "postgres" and _relation_exists_pg(db, index_name):
            continue
        db.execute(stmt)
    for table, cols in COLUMN_MIGRATIONS.items():
        for column, decl in cols:
            _ensure_column(db, table, column, decl)
    if db.kind == "postgres":
        _apply_comments(db)


def _lit(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def _comment_or_skip(db: Db, sql: str) -> None:
    try:
        db.execute(sql)
    except Exception as e:
        # 非属主无权 COMMENT（42501）不应阻断码表读取/校验；
        # 注释是增强元数据，真正的读写权限由后续 SQL 自己校验。
        if getattr(e, "pgcode", None) != "42501":
            raise


def _apply_comments(db: Db) -> None:
    for table, text in SET_COMMENTS.items():
        _comment_or_skip(db, f"COMMENT ON TABLE {table} IS {_lit(text)}")
    for table, cols in COL_COMMENTS.items():
        for col, text in cols.items():
            _comment_or_skip(db, f"COMMENT ON COLUMN {table}.{col} IS {_lit(text)}")


def seed_standards(db: Db) -> int:
    """写入码表。幂等：重复执行只更新，不产生重复行。返回码值条数。"""
    ensure_standards(db)
    n = 0
    with db.transaction():
        for s in CODE_SETS:
            db.execute(
                "INSERT INTO std_code_set(set_code, set_name, standard_no, standard_name, "
                "standard_kind, version, source_url, verified, note) VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT (set_code) DO UPDATE SET set_name=excluded.set_name, "
                "standard_no=excluded.standard_no, standard_name=excluded.standard_name, "
                "standard_kind=excluded.standard_kind, version=excluded.version, "
                "source_url=excluded.source_url, verified=excluded.verified, note=excluded.note",
                (s["set_code"], s["set_name"], s["standard_no"], s["standard_name"],
                 s["standard_kind"], s["version"], s["source_url"], s["verified"], s["note"]))
            for i, item in enumerate(s["items"]):
                code, name = item[0], item[1]
                note = item[2] if len(item) > 2 else None
                db.execute(
                    "INSERT INTO std_code_item(set_code, code, name, sort_no, note) VALUES (?,?,?,?,?) "
                    "ON CONFLICT (set_code, code) DO UPDATE SET name=excluded.name, "
                    "sort_no=excluded.sort_no, note=excluded.note",
                    (s["set_code"], code, name, i, note))
                n += 1
    return n


def code_map(db: Db, set_code: str) -> dict:
    return {r["code"]: r["name"] for r in
            db.rows("SELECT code, name FROM std_code_item WHERE set_code=? ORDER BY sort_no", (set_code,))}


# ---------------------------------------------------------------
# 5. 码表校验（数据质量，与"同步一致性"是两件事）
# ---------------------------------------------------------------

def _table_exists(db: Db, name: str) -> bool:
    return bool(db.scalar(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_name = ?",
        (name,)))


def field_checks(db: Db, table: str) -> list[dict]:
    """逐字段统计码表命中情况。

    结论只有三种：
        PASS  已核实标准，且全部命中
        FAIL  已核实标准，存在未命中（= 真实脏数据）
        WARN  标准本身待核对，只统计不判定（不能拿没核实的标准卡数据）
    """
    exists = _table_exists(db, table)
    total_rows = (db.scalar(f"SELECT COUNT(*) FROM {table}") or 0) if exists else 0
    out = []
    for f in FIELD_STANDARDS:
        rec = {"column": f["column"], "label": f["label"], "kind": f["kind"],
               "standard_no": f["standard_no"], "set_code": f["set_code"],
               "note": f["note"], "total": total_rows, "nonnull": None,
               "matched": None, "unmatched": None, "rate": None,
               "samples": [], "message": ""}
        sc = f["set_code"]
        if not sc:
            rec["status"] = "-"
            rec["message"] = "无全国统一码，不做码表校验"
            out.append(rec)
            continue
        if not exists:
            rec["status"] = "INFO"
            rec["message"] = f"目标表 {table} 尚未创建，先执行 init"
            out.append(rec)
            continue
        srow = db.one("SELECT verified, standard_kind FROM std_code_set WHERE set_code=?", (sc,))
        if not srow:
            rec["status"] = "FAIL"
            rec["message"] = f"码表 {sc} 未入库，先执行「写入码表」"
            out.append(rec)
            continue
        verified = srow["verified"] or ""
        col = f["column"]
        # diag_name 这类"名称列"要拿 diag_code 去查码表，再比对名称是否一致
        src_col = f.get("code_column") or col
        on = f"s.set_code=? AND s.code=t.{src_col}"
        if f.get("match_on") == "name":
            on += f" AND s.name=t.{col}"
        nonnull = db.scalar(f"SELECT COUNT(*) FROM {table} WHERE {col} IS NOT NULL") or 0
        matched = db.scalar(
            f"SELECT COUNT(*) FROM {table} t JOIN std_code_item s ON {on} "
            f"WHERE t.{col} IS NOT NULL", (sc,)) or 0
        unmatched = nonnull - matched
        samples = db.rows(
            f"SELECT t.{col} AS code, COUNT(*) AS n FROM {table} t "
            f"LEFT JOIN std_code_item s ON {on} "
            f"WHERE t.{col} IS NOT NULL AND s.code IS NULL "
            f"GROUP BY t.{col} ORDER BY n DESC LIMIT 5", (sc,))
        rec.update(nonnull=nonnull, matched=matched, unmatched=unmatched,
                   rate=round(matched / nonnull * 100, 2) if nonnull else None,
                   samples=[{"code": s["code"], "n": s["n"]} for s in samples])
        if "待核对" in verified:
            rec["status"] = "WARN"
            rec["message"] = "标准码值尚未核实，仅统计，不作为合规结论"
        elif unmatched:
            rec["status"] = "FAIL"
            rec["message"] = f"存在 {unmatched} 行非国标码值"
        else:
            rec["status"] = "PASS"
            rec["message"] = "全部命中标准码值"
        out.append(rec)
    return out


def has_standards(db: Db) -> bool:
    """码表是否已经建过（不判断有没有数据）。"""
    return _table_exists(db, "std_code_set") and _table_exists(db, "std_code_item")


def check_report(db: Db, table: str) -> dict:
    ensure_standards(db)   # 没建过就建空表，后面会给出"码表未入库"的结论，而不是抛异常
    fields = field_checks(db, table)
    judged = [f for f in fields if f["nonnull"]]
    nonnull = sum(f["nonnull"] or 0 for f in judged)
    unmatched = sum(f["unmatched"] or 0 for f in judged)
    return {
        "table": table,
        "fields": fields,
        "coverage": coverage(),
        "fail": sum(1 for f in fields if f["status"] == "FAIL"),
        "warn": sum(1 for f in fields if f["status"] == "WARN"),
        "pass": sum(1 for f in fields if f["status"] == "PASS"),
        "judged_rows": nonnull,
        "unmatched_rows": unmatched,
        "unmatched_pct": round(unmatched / nonnull * 100, 2) if nonnull else None,
    }


def report_lines(rep: dict) -> list[str]:
    c = rep["coverage"]
    out = [f"字段标准覆盖：{c['with_standard']}/{c['total']}（{c['pct']}%）"
           f"  其中带码表 {c['with_code_set']} 个，院内自定义 {c['local']} 个"]
    for f in rep["fields"]:
        if f["status"] == "-":
            continue
        rate = "-" if f["rate"] is None else f"{f['rate']}%"
        out.append(f"  {f['status']:<5}{f['column']:<12}{str(f['standard_no'] or ''):<18}"
                   f"命中 {rate:<8}{f['message']}")
        for s in f["samples"]:
            out.append(f"        未命中码值 {s['code']!r} × {s['n']}")
    out.append(f"合计：PASS {rep['pass']} / WARN {rep['warn']} / FAIL {rep['fail']}；"
               f"非空值未命中率 "
               f"{'-' if rep['unmatched_pct'] is None else str(rep['unmatched_pct']) + '%'}")
    return out


# ---------------------------------------------------------------
# 6. 标准落地：DWD 标准化视图
#    码表放在数仓侧（目标库），视图把码值翻译成标准名称，
#    并给出 *_std_ok 命中标记，下游 DM 直接用这个视图，不重复 JOIN。
# ---------------------------------------------------------------

STD_VIEW = "v_dwd_visit_diag_std"

VIEW_TABLE_COMMENT = (
    "DWD 标准化视图：在同步落地表之上按国标码表翻译性别/就诊类型/行政区划，"
    "并给出命中标记；未命中的码值不丢弃，保留原码 + 名称补「未匹配」，保证可追溯"
)

VIEW_COL_COMMENTS = {
    "gender_name": "性别标准名称（GB/T 2261.1-2003），未命中时补「未匹配」",
    "gender_std_ok": "性别是否为标准码值：true/false",
    "visit_type_name": "就诊类型标准名称（WS/T 364-2023，待核对）",
    "visit_type_std_ok": "就诊类型是否为标准码值",
    "region_name": "行政区划名称（GB/T 2260），未命中时补「未匹配」",
    "region_std_ok": "行政区划是否为标准码值",
}


def view_sql(table: str, tech_columns: bool = True) -> str:
    batch = ",\n       d._batch_id" if tech_columns else ""
    return f"""CREATE OR REPLACE VIEW {STD_VIEW} AS
SELECT d.row_id,
       d.visit_id,
       d.diag_seq,
       d.patient_key,
       d.dept_code,
       d.diag_code,
       d.diag_name,
       d.visit_time,
       d.doctor_hash,
       d.amount,
       d.gender,
       COALESCE(g.name, '未匹配') AS gender_name,
       (g.code IS NOT NULL)      AS gender_std_ok,
       d.visit_type,
       COALESCE(vt.name, '未匹配') AS visit_type_name,
       (vt.code IS NOT NULL)      AS visit_type_std_ok,
       d.region_code,
       COALESCE(rg.name, '未匹配') AS region_name,
       (rg.code IS NOT NULL)      AS region_std_ok{batch}
FROM {table} d
LEFT JOIN std_code_item g  ON g.set_code  = 'GENDER'     AND g.code  = d.gender
LEFT JOIN std_code_item vt ON vt.set_code = 'VISIT_TYPE' AND vt.code = d.visit_type
LEFT JOIN std_code_item rg ON rg.set_code = 'REGION'     AND rg.code = d.region_code"""


def _relation_owned_by_current_user(db: Db, name: str) -> bool:
    return bool(db.scalar(
        "SELECT 1 FROM pg_class WHERE oid = to_regclass(?) "
        "AND pg_get_userbyid(relowner) = current_user", (name,)))


def ensure_std_view(db: Db, table: str, tech_columns: bool = True) -> bool:
    """建/刷新标准化视图；仅支持 PostgreSQL。"""
    if db.kind != "postgres":
        return False
    ensure_standards(db)
    # 视图可能由 DBA 预先创建；非属主无法 CREATE OR REPLACE VIEW，已有就保留。
    if _relation_exists_pg(db, STD_VIEW) and not _relation_owned_by_current_user(db, STD_VIEW):
        _comment_or_skip(db, f"COMMENT ON VIEW {STD_VIEW} IS {_lit(VIEW_TABLE_COMMENT)}")
        for col, text in VIEW_COL_COMMENTS.items():
            _comment_or_skip(db, f"COMMENT ON COLUMN {STD_VIEW}.{col} IS {_lit(text)}")
        return True
    try:
        db.execute(view_sql(table, tech_columns))
    except Exception as e:
        if getattr(e, "pgcode", None) != "42501":
            raise
        user = dbprobe.current_user(db)
        raise dbprobe.DdlPermissionError(
            f"建标准视图 {STD_VIEW} 失败：当前账号 {user} 没有权限（在 schema 里要有 CREATE）。\n"
            f"  让 DBA 执行：GRANT CREATE ON SCHEMA <schema> TO {user};") from None
    _comment_or_skip(db, f"COMMENT ON VIEW {STD_VIEW} IS {_lit(VIEW_TABLE_COMMENT)}")
    for col, text in VIEW_COL_COMMENTS.items():
        _comment_or_skip(db, f"COMMENT ON COLUMN {STD_VIEW}.{col} IS {_lit(text)}")
    return True
