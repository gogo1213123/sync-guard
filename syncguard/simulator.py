"""模拟数据生成器。

全部为程序生成的虚构数据：机构、编码、姓名哈希都由随机数产生，
与任何真实医院、患者、系统无关。

性别 / 就诊类型 / 行政区划三个字段按国标码值生成，
并可用 dirty 参数按比例注入"非国标码值"——这是故意的：
同步一致性（不丢不重）和数据合规（码值合不合国标）是两件事，
演示里要能同时看到"同步全对、但存在脏码"。
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import random

from syncguard import dbprobe
from syncguard.db import Db
from syncguard.schema import BUSINESS_COLUMNS, source_ddl

DEPTS = [f"D{i:02d}" for i in range(1, 41)]
DIAGS = [
    ("E11.900", "2型糖尿病"),
    ("I10.x00", "高血压病"),
    ("J18.900", "肺炎"),
    ("K29.500", "慢性胃炎"),
    ("N18.500", "慢性肾脏病5期"),
    ("I63.900", "脑梗死"),
    ("S72.001", "股骨颈骨折"),
    ("O80.000", "顺产"),
    ("H25.900", "老年性白内障"),
    ("C34.900", "肺恶性肿瘤"),
]

# 码值 + 权重（GB/T 2261.1-2003 / WS/T 364-2023 占位 / GB/T 2260）
GENDERS = [("1", 48), ("2", 50), ("0", 2)]
VISIT_TYPES = [("1", 62), ("2", 12), ("3", 26)]
REGIONS = [("440106", 45), ("440104", 35), ("440305", 20)]

# 国标里不存在、但真实系统里常见的脏码
DIRTY_GENDER = ["3", "M"]
DIRTY_REGION = ["999999"]

COLS = ", ".join(BUSINESS_COLUMNS)
MARKS = ",".join(["?"] * len(BUSINESS_COLUMNS))


def _hash8(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


def _pick(rnd: random.Random, weighted: list) -> str:
    return rnd.choices([w[0] for w in weighted], weights=[w[1] for w in weighted])[0]


def _codes(rnd: random.Random, dirty: float) -> tuple:
    """返回 (gender, visit_type, region_code)，按 dirty 比例掺入非国标码值。"""
    gender, region = _pick(rnd, GENDERS), _pick(rnd, REGIONS)
    if dirty > 0 and rnd.random() < dirty:
        # 一半脏在性别，一半脏在行政区划；就诊类型是占位码，不掺脏
        if rnd.random() < 0.5:
            gender = rnd.choice(DIRTY_GENDER)
        else:
            region = rnd.choice(DIRTY_REGION)
    return gender, _pick(rnd, VISIT_TYPES), region


def generate(src: Db, table: str, rows: int, seed: int = 42, start: str = "2026-01-01",
             batch: int = 2000, dirty: float = 0.01) -> int:
    """生成 rows 行门诊诊断记录；主键 (visit_id, diag_seq) 唯一，row_id 连续。

    整个生成过程放在一个事务里：autocommit 模式下 executemany 会退化成
    逐行隐式事务，每行一次 WAL fsync，性能差一个数量级。

    dirty：注入非国标码值的比例（默认 1%），传 0 生成全合规数据。
    """
    dbprobe.raise_if_denied(dbprobe.apply_ddl(src, source_ddl(table)))
    rnd = random.Random(seed)
    base = _dt.datetime.strptime(start, "%Y-%m-%d")
    total = 0
    payload = []
    with src.transaction():
        for i in range(1, rows + 1):
            ts = base + _dt.timedelta(minutes=i * 7)
            code, name = rnd.choice(DIAGS)
            gender, visit_type, region = _codes(rnd, dirty)
            payload.append((
                i,
                "V" + ts.strftime("%Y%m%d") + f"{i:07d}",
                rnd.randint(1, 3),
                f"P{rnd.randrange(1, max(2, rows // 4)):06d}",
                None if rnd.random() < 0.02 else rnd.choice(DEPTS),
                code,
                name,
                ts.strftime("%Y-%m-%d %H:%M:%S"),
                _hash8(f"doctor-{rnd.randrange(1, 200)}"),
                None if rnd.random() < 0.05 else f"{round(rnd.uniform(8, 2400), 2):.2f}",
                gender,
                visit_type,
                region,
            ))
            if len(payload) >= batch:
                src.bulk_write(f"INSERT INTO {table} ({COLS})", "", len(BUSINESS_COLUMNS), payload)
                total += len(payload)
                payload.clear()
        if payload:
            src.bulk_write(f"INSERT INTO {table} ({COLS})", "", len(BUSINESS_COLUMNS), payload)
            total += len(payload)
    return total


def inject_rows(src: Db, table: str, n: int, seed: int = 777) -> int:
    """抽取过程中模拟源端写入：插到最前面（visit_time 更早）但 row_id 在最后。"""
    rnd = random.Random(seed)
    mx = src.scalar(f"SELECT COALESCE(MAX(row_id),0) FROM {table}")
    payload = []
    for k in range(n):
        code, name = rnd.choice(DIAGS)
        gender, visit_type, region = _codes(rnd, 0.0)
        payload.append((
            mx + 1 + k,
            f"VX{rnd.randrange(10**9, 10**10)}",
            1,
            f"PX{rnd.randrange(1, 9999):05d}",
            rnd.choice(DEPTS),
            code,
            name,
            "2025-12-31 23:%02d:%02d" % (k % 60, (k * 7) % 60),
            _hash8(f"doctor-{rnd.randrange(1, 200)}"),
            f"{round(rnd.uniform(8, 2400), 2):.2f}",
            gender,
            visit_type,
            region,
        ))
    src.bulk_write(f"INSERT INTO {table} ({COLS})", "", len(BUSINESS_COLUMNS), payload)
    return len(payload)



LAB_ITEMS = ["血红蛋白测定", "白细胞计数", "血小板计数", "空腹血糖"]
LAB_DIRTY_ITEM = "血常规备注"      # 规则表里标注「是否开发=否」的项目，用来验证过滤


def generate_lab_report(src: Db, table: str, rows: int = 2000, seed: int = 42) -> int:
    """生成检验报告模拟数据（每行 = 一份报告里的一个项目）。

    列：empi / item_name / result_num / result_text / report_time
    一个 (empi, report_time) = 一份报告，含 1~3 个项目；约 5% 取值列为空。
    """
    dbprobe.raise_if_denied(dbprobe.apply_ddl(src, [
        f"CREATE TABLE IF NOT EXISTS {table} ("
        "empi TEXT, item_name TEXT, result_num REAL, result_text TEXT, report_time TEXT)"]))
    rnd = random.Random(seed)
    base = _dt.datetime(2026, 1, 1)
    payload = []
    with src.transaction():
        for i in range(1, rows + 1):
            empi = f"P{rnd.randrange(1, max(2, rows // 6) + 1):06d}"
            ts = (base + _dt.timedelta(minutes=i * 3)).strftime("%Y-%m-%d %H:%M:%S")
            for item in rnd.sample(LAB_ITEMS, k=rnd.randint(1, 3)):
                num = round(rnd.uniform(1, 200), 2)
                payload.append((empi, item,
                                None if rnd.random() < 0.05 else num,
                                str(num), ts))
            if rnd.random() < 0.05:
                payload.append((empi, LAB_DIRTY_ITEM, None, "复检", ts))
        if payload:
            src.bulk_write(
                f"INSERT INTO {table} (empi, item_name, result_num, result_text, report_time)",
                "", 5, payload)
    return len(payload)
