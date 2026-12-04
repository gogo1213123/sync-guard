"""spec.py：采集目录 DOCX 解析 / DDL 生成 / 链路骨架。

用例自己造一个最小 DOCX（只含 word/document.xml），不依赖真实采集目录 ——
真实目录是内部文件，不进仓库。
"""
from __future__ import annotations

import zipfile
from xml.sax.saxutils import escape

import pytest

from syncguard import spec

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _p(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def _tbl(rows) -> str:
    out = ["<w:tbl>"]
    for row in rows:
        out.append("<w:tr>")
        for cell in row:
            out.append(f'<w:tc><w:p><w:r><w:t xml:space="preserve">{escape(cell)}</w:t></w:r></w:p></w:tc>')
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def make_docx(path, blocks):
    body = []
    for kind, val in blocks:
        body.append(_p(val) if kind == "p" else _tbl(val))
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{"".join(body)}</w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    return str(path)


HEX_HEADER = ["序号", "数据项名称", "数据项代码", "数据类型", "长度", "是否必填", "主键", "说明", "值域定义"]
QAN_HEADER = ["字段名", "数据项", "类型", "宽度", "要求", "说明", "来源"]


@pytest.fixture
def hexin_docx(tmp_path):
    path = tmp_path / "hexin.docx"
    make_docx(path, [
        ("p", "3.1. 门急诊诊疗信息"),
        ("p", "业务说明：每天凌晨上传前一天数据"),
        ("p", "表名：ods_outpatient_info"),
        ("tbl", [
            HEX_HEADER,
            ["1", "机构编码", "organiz_code", "字符型", "18", "是", "Y", "机构唯一标识", ""],
            ["2", "就诊流水号", "adm_no", "字符型", "64", "是", "Y", "就诊时生成", ""],
            ["3", "患者姓名", "patient_name", "字符型", "50", "是", "N", "无名填 -", ""],
            ["4", "年龄", "age", "数值", "3", "", "N", "", ""],
            ["5", "备注", "remark", "字符型", "文本", "", "N", "", ""],
            ["6", "金额", "amount", "数值", "12,2", "", "N", "", ""],
            ["7", "出生日期", "birth_date", "日期", "8", "", "N", "", ""],
        ]),
        ("p", "3.2. 门急诊诊断信息列表"),
        ("p", "建议提供模块：门诊医生工作站"),
        ("p", "表名：ods_outpatient_judge_infolist"),
        ("tbl", [
            HEX_HEADER,
            ["1", "机构编码", "organiz_code", "字符型", "18", "是", "Y", "", ""],
            ["2", "就诊流水号", "adm_no", "字符型", "64", "是", "Y", "", ""],
            ["3", "诊断名称", "diag_name", "字符型", "200", "是", "N", "", ""],
        ]),
    ])
    return str(path)


def test_parse_hexin_layout(hexin_docx):
    cat = spec.parse_docx(hexin_docx)
    assert len(cat.datasets) == 2
    d = cat.datasets[0]
    assert d.title == "门急诊诊疗信息"
    assert d.section == "3.1"
    assert d.table == "ods_outpatient_info"
    assert len(d.fields) == 7
    assert [f.code for f in d.pk_fields] == ["organiz_code", "adm_no"]
    assert d.fields[0].required and d.fields[3].required is False


def test_title_not_taken_from_noise_paragraph(hexin_docx):
    """回归：标题绝不能取『建议提供模块：…』这种说明段（v0.8.0 初版把 15 张表并成 10 张）。"""
    cat = spec.parse_docx(hexin_docx)
    assert cat.datasets[1].title == "门急诊诊断信息列表"
    assert "建议提供" not in cat.datasets[1].title
    assert cat.datasets[1].table == "ods_outpatient_judge_infolist"


def test_type_mapping_pg():
    f_char = spec.Field("机构编码", "organiz_code", "字符型", "18", True)
    f_text = spec.Field("备注", "remark", "字符型", "文本", False)
    f_num = spec.Field("金额", "amount", "数值", "12,2", False)
    f_int = spec.Field("年龄", "age", "数值", "3", False)
    f_date = spec.Field("出生日期", "birth_date", "日期", "8", False)
    assert spec.sql_type(f_char, "pg") == "varchar(18)"
    assert spec.sql_type(f_text, "pg") == "text"
    assert spec.sql_type(f_num, "pg") == "numeric(12,2)"
    assert spec.sql_type(f_int, "pg") == "numeric(3)"
    assert spec.sql_type(f_date, "pg") == "date"


def test_type_mapping_quanmin_codes():
    """全民目录用 ISO 9735 口径：S1/N/DT/D + AN..64 / N3..5,2 / DT15 / D8。"""
    assert spec.sql_type(spec.Field("x", "a", "S1", "AN..64", True), "pg") == "varchar(64)"
    assert spec.sql_type(spec.Field("x", "a", "S1", "AN..2000", True), "mysql") == "varchar(2000)"
    assert spec.sql_type(spec.Field("x", "a", "S1", "AN..8000", True), "mysql") == "text"
    assert spec.sql_type(spec.Field("x", "a", "S1", "AN..8000", True), "pg") == "text"
    assert spec.sql_type(spec.Field("x", "a", "N", "N3..5,2", False), "pg") == "numeric(5,2)"
    assert spec.sql_type(spec.Field("x", "a", "N", "N..4", False), "mysql") == "decimal(4)"
    assert spec.sql_type(spec.Field("x", "a", "DT", "DT15", False), "pg") == "timestamp"
    assert spec.sql_type(spec.Field("x", "a", "D", "D8", False), "pg") == "date"


def test_parse_quanmin_layout(tmp_path):
    path = tmp_path / "qan.docx"
    make_docx(path, [
        ("p", "门急诊就诊记录（t_outpat_diag_record）"),
        ("p", "业务说明：每天凌晨上传"),
        ("p", "建议提供数据表：就诊记录表"),
        ("tbl", [
            QAN_HEADER,
            ["diag_no", "就诊流水号", "S1", "AN..32", "必填", "联合主键：就诊流水号", "GB"],
            ["org_code", "机构代码", "S1", "AN..32", "必填", "联合主键", ""],
            ["patient_name", "患者姓名", "S1", "AN..50", "必填", "", "GB"],
            ["age", "年龄", "N", "N..3", "有则必填", "", ""],
        ]),
    ])
    cat = spec.parse_docx(str(path))
    assert len(cat.datasets) == 1
    d = cat.datasets[0]
    assert d.table == "t_outpat_diag_record"
    assert d.title == "门急诊就诊记录"
    assert [f.code for f in d.pk_fields] == ["diag_no", "org_code"]
    assert d.fields[2].required is True       # 必填
    assert d.fields[3].required is False      # 有则必填 -> 允许 NULL


def test_ddl_pg_has_pk_and_comments(hexin_docx):
    cat = spec.parse_docx(hexin_docx)
    sql = spec.render_ddl(cat, "pg", "ods", "")
    assert 'CREATE TABLE IF NOT EXISTS ods.ods_outpatient_info' in sql
    assert 'PRIMARY KEY ("organiz_code", "adm_no")' in sql
    assert "COMMENT ON TABLE ods.ods_outpatient_info IS '门急诊诊疗信息'" in sql
    assert '"organiz_code" varchar(18) NOT NULL' in sql
    assert '"age" numeric(3)' in sql


def test_ddl_mysql_and_sqlite_quoting(hexin_docx):
    cat = spec.parse_docx(hexin_docx)
    my = spec.render_ddl(cat, "mysql", "", "")
    assert "`organiz_code` varchar(18) NOT NULL" in my
    assert "COMMENT '机构编码｜字符型18'" in my
    lite = spec.render_ddl(cat, "sqlite", "", "")
    assert '"organiz_code" TEXT NOT NULL' in lite
    assert "COMMENT ON TABLE" not in lite


def test_prefix_not_doubled(hexin_docx):
    """文档自带 ods_ 前缀时，--prefix ods_ 不应拼成 ods_ods_。"""
    cat = spec.parse_docx(hexin_docx)
    sql = spec.render_ddl(cat, "pg", "", "ods_")
    assert "ods_ods_outpatient_info" not in sql
    sql2 = spec.render_ddl(cat, "pg", "", "dwd_")
    assert "dwd_ods_outpatient_info" in sql2


def test_lineages_group_by_entity_key(hexin_docx):
    cat = spec.parse_docx(hexin_docx)
    groups = spec.lineages(cat, conn="c1", schema="ods", prefix="")
    assert len(groups) == 1
    hops = groups[0]["hops"]
    assert [h["table"] for h in hops] == ["ods_outpatient_info", "ods_outpatient_judge_infolist"]
    assert all("adm_no" in h["key_cols"] for h in hops)
    assert all(h["conn"] == "c1" for h in hops)


def test_lineages_solo_when_no_entity_key(tmp_path):
    path = tmp_path / "kpi.docx"
    make_docx(path, [
        ("p", "9.1. 资源配置与运行指标"),
        ("p", "表名：t_resource_allocation_indicators"),
        ("tbl", [
            HEX_HEADER,
            ["1", "机构编码", "organiz_code", "字符型", "18", "是", "Y", "", ""],
            ["2", "数据所属期间", "period_datetime", "时间", "", "是", "Y", "", ""],
        ]),
    ])
    cat = spec.parse_docx(str(path))
    groups = spec.lineages(cat, prefix="")
    assert len(groups) == 1
    assert groups[0]["hops"][0]["key_cols"] == ["organiz_code", "period_datetime"]


def test_unknown_dialect_rejected(tmp_path):
    cat = spec.Catalog(source="x", datasets=[spec.Dataset(title="t", table="t")])
    with pytest.raises(ValueError):
        spec.render_ddl(cat, "oracle")


def test_pg_comment_quotes_uppercase_column(tmp_path):
    """回归：KPI 类表的列名是大写（F_B0201_A0900），COMMENT ON COLUMN 漏引号会
    被 PG 折成小写而报『字段不存在』——真库验证时踩到过。"""
    path = tmp_path / "kpi_upper.docx"
    make_docx(path, [
        ("p", "6.1. 医疗服务能力与医院质量安全指标"),
        ("p", "表名：t_medical_service_indicators"),
        ("tbl", [
            HEX_HEADER,
            ["1", "机构编码", "organiz_code", "字符型", "18", "是", "Y", "", ""],
            ["2", "出院患者为关键指标", "F_B0201_A0900", "数值", "12,2", "是", "N", "分子", ""],
        ]),
    ])
    cat = spec.parse_docx(str(path))
    sql = spec.render_ddl(cat, "pg", "", "")
    assert '"F_B0201_A0900" numeric(12,2) NOT NULL' in sql
    assert 'COMMENT ON COLUMN t_medical_service_indicators."F_B0201_A0900"' in sql
