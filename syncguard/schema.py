"""源端 / 目标端表结构（演示用模拟数据，字段名不对应任何真实系统）。"""
from __future__ import annotations

from syncguard import dbprobe
from syncguard.config import JobConfig

BUSINESS_DDL = """
    row_id       INTEGER NOT NULL,
    visit_id     TEXT    NOT NULL,
    diag_seq     INTEGER NOT NULL,
    patient_key  TEXT    NOT NULL,
    dept_code    TEXT,
    diag_code    TEXT    NOT NULL,
    diag_name    TEXT,
    visit_time   TIMESTAMP NOT NULL,
    doctor_hash  TEXT,
    amount       NUMERIC(12,2),
    gender       TEXT,
    visit_type   TEXT,
    region_code  TEXT
"""

# 业务列（顺序即建表顺序）：源端、目标端、模拟数据、测试共用这一份，
# 避免"建表 13 列、同步 10 列"这种只有跑起来才发现的错位。
BUSINESS_COLUMNS = [
    "row_id", "visit_id", "diag_seq", "patient_key", "dept_code",
    "diag_code", "diag_name", "visit_time", "doctor_hash", "amount",
    "gender", "visit_type", "region_code",
]


def _index_stem(table: str) -> str:
    """索引名里不能带点：schema.table -> schema_table。"""
    return table.replace(".", "_")


def source_ddl(table: str) -> list[str]:
    stem = _index_stem(table)
    return [
        f"CREATE TABLE IF NOT EXISTS {table} ({BUSINESS_DDL}, UNIQUE(visit_id, diag_seq))",
        f"CREATE INDEX IF NOT EXISTS ix_{stem}_row_id ON {table}(row_id)",
        f"CREATE INDEX IF NOT EXISTS ix_{stem}_visit_time ON {table}(visit_time)",
    ]


def target_ddl(cfg: JobConfig) -> list[str]:
    mp = getattr(cfg, "mapping", None)
    if mp is not None:                    # 映射作业：目标表结构来自映射规格
        return mp.ddl(tech_columns=cfg.tech_columns)
    t = cfg.target_table
    tech = ""
    if cfg.tech_columns:
        tech = (
            ",\n    _batch_id   TEXT    NOT NULL,"
            "\n    _first_batch_id TEXT,"
            "\n    _shard_no   INTEGER NOT NULL,"
            "\n    _row_hash   TEXT    NOT NULL,"
            "\n    _loaded_at  TIMESTAMPTZ NOT NULL"
        )
    stem = _index_stem(t)
    stmts = [f"CREATE TABLE IF NOT EXISTS {t} ({BUSINESS_DDL}{tech})"]
    if cfg.unique_key:
        stmts.append(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{stem}_bk ON {t}(visit_id, diag_seq)")
    if cfg.tech_columns:
        stmts.append(f"CREATE INDEX IF NOT EXISTS ix_{stem}_batch ON {t}(_batch_id, _shard_no)")
    return stmts


CONTROL_DDL = [
    """CREATE TABLE IF NOT EXISTS ctl_batch (
        batch_id      TEXT PRIMARY KEY,
        job           TEXT NOT NULL,
        status        TEXT NOT NULL,
        started_at    TIMESTAMPTZ NOT NULL,
        finished_at   TIMESTAMPTZ,
        total_shards  INTEGER NOT NULL DEFAULT 0,
        params        TEXT,
        note          TEXT,
        owner         TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS ctl_shard (
        batch_id     TEXT NOT NULL,
        shard_no     INTEGER NOT NULL,
        lo           INTEGER NOT NULL,
        hi           INTEGER NOT NULL,
        status       TEXT NOT NULL,
        rows_read    INTEGER NOT NULL DEFAULT 0,
        rows_written INTEGER NOT NULL DEFAULT 0,
        started_at   TIMESTAMPTZ,
        data_at      TIMESTAMPTZ,
        finished_at  TIMESTAMPTZ,
        error        TEXT,
        worker       TEXT,
        elapsed_ms   INTEGER,
        PRIMARY KEY (batch_id, shard_no)
    )""",
    """CREATE TABLE IF NOT EXISTS ctl_audit (
        event_id  TEXT PRIMARY KEY,
        ts        TIMESTAMPTZ NOT NULL,
        batch_id  TEXT,
        event     TEXT NOT NULL,
        detail    TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS ctl_recon (
        batch_id   TEXT NOT NULL,
        layer      TEXT NOT NULL,
        status     TEXT NOT NULL,
        detail     TEXT,
        checked_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (batch_id, layer)
    )""",    """CREATE TABLE IF NOT EXISTS ctl_quality (
        batch_id     TEXT NOT NULL,
        rule_id      TEXT NOT NULL,
        status       TEXT NOT NULL,
        checked_rows INTEGER NOT NULL DEFAULT 0,
        failed_rows  INTEGER NOT NULL DEFAULT 0,
        detail       TEXT,
        checked_at   TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (batch_id, rule_id)
    )""",
    """CREATE TABLE IF NOT EXISTS ctl_before_image (
        batch_id    TEXT NOT NULL,
        shard_no    INTEGER NOT NULL,
        table_name  TEXT NOT NULL,
        key_json    TEXT NOT NULL,
        row_json    TEXT NOT NULL,
        captured_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (batch_id, shard_no, table_name, key_json)
    )""",
]
# =====================================================================
# 表与字段注释（PostgreSQL 原生 COMMENT ON）
# =====================================================================

BUSINESS_COMMENTS = {
    "row_id": "行号：演示数据用的连续整数，不是业务主键；仅作为分片切分列",
    "visit_id": "就诊流水号：模拟值，格式 V+日期+序号，与真实就诊号无关",
    "diag_seq": "诊断序号：同一次就诊内的第几条诊断，与 visit_id 共同构成业务主键",
    "patient_key": "患者标识：模拟数据中的匿名键，不含姓名、身份证、病历号等可识别信息",
    "dept_code": "科室编码：模拟编码 D01~D40，约 2% 为空",
    "diag_code": "诊断编码：ICD 风格的模拟编码，非真实病案数据",
    "diag_name": "诊断名称：与 diag_code 对应的中文名称",
    "visit_time": "就诊时间：timestamp，无时区（医院本地墙上时间）",
    "doctor_hash": "医生标识哈希：8 位 MD5 前缀，单向不可逆",
    "amount": "金额（元）：numeric(12,2) 精确十进制，约 5% 为空",
    "gender": "性别：取值遵循 GB/T 2261.1-2003（0 未知 / 1 男 / 2 女 / 9 未说明）；"
              "演示数据中人为注入约 1% 非国标码值，用于验证码表校验能不能抓到脏数据",
    "visit_type": "就诊类型：值域按 WS/T 364-2023（码值待核对），当前为演示占位码",
    "region_code": "行政区划代码：6 位，遵循 GB/T 2260，到区县级",
}

TECH_COMMENTS = {
    "_batch_id": "写入批次号：B+UTC时间+随机后缀，是批次查询、对账、回滚的依据",
    "_first_batch_id": "首次写入批次号：这一行第一次由哪一批写进来（upsert 覆盖不改，回滚用它判断「本批创建的行是否已被更晚批次占用」）",
    "_shard_no": "分片序号：该批次内的第几个分片，与 _batch_id 一起定位残行",
    "_row_hash": "内容指纹：业务列按固定规则序列化后的 MD5，用于内容层对账",
    "_loaded_at": "写入时间：timestamptz，UTC 瞬间",
}

CONTROL_COMMENTS = {
    "ctl_batch": (
        "同步批次登记表：一次执行一行，记录状态与分片总数",
        {
            "batch_id": "批次号（主键）",
            "job": "作业名，对应用户作业目录 jobs/*.yaml 中的 name",
            "status": "批次状态：running / committed / failed / rolled_back",
            "started_at": "批次开始时间（timestamptz）",
            "finished_at": "批次结束时间（timestamptz），未结束时为空",
            "total_shards": "本批次分片总数",
            "params": "本次运行的参数快照（JSON）：分片大小、分页大小、写模式等",
            "note": "备注，例如回滚删除行数",
            "owner": "批次归属账号（v4.0.0 账号隔离）；升级前的老批次为空",
        },
    ),
    "ctl_shard": (
        "分片执行状态表：批次内每个分片一行，记录两个提交点之间的状态",
        {
            "batch_id": "所属批次号，与 ctl_batch.batch_id 关联",
            "shard_no": "分片序号，在批次内唯一",
            "lo": "分片下界（含），对应 shard.column 的取值",
            "hi": "分片上界（含）",
            "status": "分片状态：pending / running / data_committed / committed / failed",
            "rows_read": "本分片从源端读取的行数",
            "rows_written": "本分片写入目标端的行数",
            "started_at": "分片开始执行时间（timestamptz）",
            "data_at": "数据事务提交时间（timestamptz）：数据已落库但检查点未写，崩溃窗口起点",
            "finished_at": "检查点提交时间（timestamptz）：状态置为 committed 的时间",
            "error": "失败原因，截断到 2000 字符",
            "worker": "处理该分片的进程标识（多进程抢占时写入，单进程为空）",
            "elapsed_ms": "该分片数据事务的耗时（毫秒），用于吞吐与慢分片分析",
        },
    ),
    "ctl_audit": (
        "执行审计日志：记录创建、恢复、残行清理、提交、回滚、熔断等事件",
        {
            "event_id": "事件 ID（uuid）",
            "ts": "事件发生时间（timestamptz）",
            "batch_id": "关联批次号；源端为空熔断等场景可为空",
            "event": "事件类型：BATCH_CREATED / BATCH_RESUMED / RECOVER_RESIDUAL / "
                     "RECOVER_IDEMPOTENT / BATCH_COMMITTED / BATCH_ROLLED_BACK / SOURCE_EMPTY",
            "detail": "事件详情，例如受影响行数",
        },
    ),
    "ctl_quality": (
        "数据质量规则结果：每条规则每批次一行（batch_id 为空串表示全表口径）",
        {
            "batch_id": "批次号；空串表示未绑定批次的整表检查",
            "rule_id": "规则 ID，对应作业 YAML 里 quality.rules[].id",
            "status": "结论：PASS / WARN / FAIL（severity=warn 的失败降级为 WARN）",
            "checked_rows": "本次检查的行数",
            "failed_rows": "命中规则（不合规）的行数",
            "detail": "规则明细 JSON：类型、阈值、样本值等",
            "checked_at": "检查时间（timestamptz）",
        },
    ),
    "ctl_before_image": (
        "UPSERT 覆盖前镜像：一行在被子批次覆盖前，把旧值整行存下来，供回滚还原",
        {
            "batch_id": "所属批次号",
            "shard_no": "分片序号",
            "table_name": "目标表名",
            "key_json": "业务主键的规范化 JSON，用于回滚时定位行",
            "row_json": "被覆盖行的完整快照（业务列 + 技术列），JSON",
            "captured_at": "抓取时间（timestamptz）",
        },
    ),
    "ctl_recon": (
        "四层对账结果表：每个批次每层一行",
        {
            "batch_id": "批次号",
            "layer": "对账层：L1_commit（提交状态）/ L2_rowcount（行数）/ "
                     "L3_keyset（主键集合）/ L4_fingerprint（内容指纹）",
            "status": "该层结论：PASS / FAIL / WARN",
            "detail": "该层明细（JSON），含源端/目标端计数与差异样本",
            "checked_at": "对账执行时间（timestamptz）",
        },
    ),
}


def _lit(text: str) -> str:
    """SQL 字符串字面量：单引号加倍。"""
    return "'" + str(text).replace("'", "''") + "'"


def source_comment_map(cfg: JobConfig) -> dict:
    return {cfg.source_table: {
        "table": "源端门诊诊断明细（程序生成的模拟数据，不含任何真实患者或机构信息）",
        "columns": dict(BUSINESS_COMMENTS),
    }}


def target_comment_map(cfg: JobConfig) -> dict:
    mp = getattr(cfg, "mapping", None)
    if mp is not None:
        cols = {}
        for f in mp.fields:
            if f.code_map:
                text = f"映射字段：{f.source or f.kind} -> {f.target}，码值取自 {f.code_map}"
            elif f.kind == "const":
                text = f"映射字段：常量 {f.const!r}"
            elif f.kind == "concat":
                text = "映射字段：" + "+".join(f.concat or []) + " 拼接"
            else:
                text = f"映射字段：{f.source} 直取"
            if f.not_null:
                text += "；非空"
            cols[f.target] = text
        if cfg.tech_columns:
            cols.update(TECH_COMMENTS)
        return {cfg.target_table: {
            "table": "映射生成的目标表（v0.5）：字段与类型由映射规格定义",
            "columns": cols,
        }}
    cols = dict(BUSINESS_COMMENTS)
    if cfg.tech_columns:          # 没有技术列时不能给它写注释，否则 PG 会报字段不存在
        cols.update(TECH_COMMENTS)
    out = {cfg.target_table: {
        "table": "目标端门诊诊断明细：业务列 + 批次/分片/指纹/写入时间四个技术列",
        "columns": cols,
    }}
    for name, (tcomment, ccomments) in CONTROL_COMMENTS.items():
        out[name] = {"table": tcomment, "columns": dict(ccomments)}
    return out


def _comment_or_skip(db, sql: str) -> bool:
    try:
        db.execute(sql)
        return True
    except Exception as e:
        # 表/视图可能由 DBA 预建，应用账号有读写权但不是属主；COMMENT 42501 不应阻断。
        if getattr(e, "pgcode", None) == "42501":
            return False
        raise


def apply_comments(db, mapping: dict) -> int:
    """写入表与字段注释（PostgreSQL COMMENT ON）；非属主表跳过无权限注释。"""
    count = 0
    for table, spec in mapping.items():
        if _comment_or_skip(db, f"COMMENT ON TABLE {table} IS {_lit(spec['table'])}"):
            count += 1
        for col, text in spec["columns"].items():
            if _comment_or_skip(db, f"COMMENT ON COLUMN {table}.{col} IS {_lit(text)}"):
                count += 1
    return count



def has_first_batch_column(db, table: str) -> bool:
    """v3.0.1：目标表有没有 _first_batch_id 列（升级前建的老表没有）。"""
    return bool(db.scalar(
        "SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass(?) "
        "AND attname = '_first_batch_id' AND attnum > 0 AND NOT attisdropped", (table,)))


def ensure_first_batch_column(db, table: str) -> None:
    """v3.0.1：老目标表没有 _first_batch_id 时补列并回填 —— 老数据的 _batch_id 就是首次写入批次。"""
    if has_first_batch_column(db, table):
        return
    try:
        db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS _first_batch_id TEXT")
        db.execute(f"UPDATE {table} SET _first_batch_id = _batch_id WHERE _first_batch_id IS NULL")
    except Exception as e:      # 42501 = 不是属主 → 和 dbprobe 一样给能照做的提示
        if getattr(e, "pgcode", None) == "42501":
            raise dbprobe.DdlPermissionError(
                f"给表 {table} 补列 _first_batch_id 失败：当前账号不是它的属主。\n"
                f"  让属主执行：ALTER TABLE {table} ADD COLUMN IF NOT EXISTS _first_batch_id TEXT;"
                f" UPDATE {table} SET _first_batch_id = _batch_id WHERE _first_batch_id IS NULL;") from None
        raise
