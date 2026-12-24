export interface TableMeta {
  label: string
  layer: string
  desc: string
  internal?: boolean
}

const TABLE_META: Record<string, TableMeta> = {
  src_visit_diag: {
    label: '门诊诊断源表',
    layer: '接口层',
    desc: '源系统门诊诊断明细，模拟数据，供同步作业读取'
  },
  src_lab_report: {
    label: '检验报告源表',
    layer: '接口层',
    desc: '源系统检验报告明细，每行一个检验项目（模拟数据）'
  },
  dwd_visit_diag: {
    label: '门诊诊断明细',
    layer: '存储层',
    desc: '门诊诊断明细落地表，含批次、分片、内容指纹与写入时间技术列'
  },
  dwd_visit_diag_map: {
    label: '门诊诊断标准化明细',
    layer: '存储层',
    desc: '字段映射生成的门诊诊断表，性别与区划转标准名称、金额转数值'
  },
  dws_visit_dept_diag: {
    label: '科室诊断汇总',
    layer: '轻度汇总层',
    desc: '按科室 × 诊断轻度汇总就诊次数与金额'
  },
  dwm_visit_lab: {
    label: '就诊检验融合宽表',
    layer: '融合层',
    desc: '门诊诊断与血常规按患者关联的跨域宽表，保留检验明细行'
  },
  dwa_dept_lab: {
    label: '科室检验汇总',
    layer: '中度汇总层',
    desc: '在就诊检验融合宽表上按科室汇总血常规指标'
  },
  dm_visit_dept: {
    label: '科室就诊汇总模型',
    layer: '企业模型层',
    desc: '按科室汇总就诊次数与金额的企业模型'
  },
  crf_xuechanggui: {
    label: '血常规 CRF 指标表',
    layer: '信息子层',
    desc: '血常规检验指标按就诊透视生成的 CRF 指标表'
  },
  crf_xuetang: {
    label: '血糖 CRF 指标表',
    layer: '信息子层',
    desc: '血糖检验指标按就诊透视生成的 CRF 指标表'
  },
  v_dwd_visit_diag_std: {
    label: '门诊诊断标准化视图',
    layer: '视图',
    desc: '按国标码表翻译性别、就诊类型与行政区划，并标记是否命中'
  },
  ctl_batch: {
    label: '运行批次',
    layer: '内部表',
    desc: '每次同步执行一行，记录批次状态与分片总数',
    internal: true
  },
  ctl_shard: {
    label: '分片记录',
    layer: '内部表',
    desc: '批次内每个分片一行，记录执行状态、读写的行数与耗时',
    internal: true
  },
  ctl_recon: {
    label: '对账结果',
    layer: '内部表',
    desc: '每个批次每层一行，保存四层对账结论与明细',
    internal: true
  },
  ctl_before_image: {
    label: '覆盖前镜像',
    layer: '内部表',
    desc: 'UPSERT 覆盖前保存旧行快照，供回滚还原',
    internal: true
  },
  ctl_audit: {
    label: '操作审计',
    layer: '内部表',
    desc: '记录批次创建、恢复、提交、回滚与熔断等事件',
    internal: true
  },
  ctl_quality: {
    label: '质量检查结果',
    layer: '内部表',
    desc: '每条质量规则每批次一行，记录通过、警告或失败及命中行数',
    internal: true
  },
  ctl_indicator: {
    label: '指标构建状态',
    layer: '内部表',
    desc: '每个指标作业每个表单一行，记录生成、装载与校验状态',
    internal: true
  },
  ctl_catalog_snapshot: {
    label: '目录快照（表）',
    layer: '内部表',
    desc: '每次扫描为每张表保留一行结构快照',
    internal: true
  },
  ctl_catalog_column: {
    label: '目录快照（字段）',
    layer: '内部表',
    desc: '记录快照中每个字段的序号、类型、可空性与注释',
    internal: true
  },
  ctl_schema_drift: {
    label: '结构变更记录',
    layer: '内部表',
    desc: '记录两次快照之间的加表、删表、加列、删列与改类型',
    internal: true
  },
  std_code_set: {
    label: '标准码表',
    layer: '内部表',
    desc: '每张码表一行，登记标准号、性质、版本、来源与核实状态',
    internal: true
  },
  std_code_item: {
    label: '标准码值',
    layer: '内部表',
    desc: '保存码值与标准名称，可追溯到对应标准码表',
    internal: true
  }
}

interface JobEntry {
  label: string
  desc: string
}

const JOB_META: Record<string, JobEntry> = {
  outpatient_diag_pg: {
    label: '门诊诊断同步（直连）',
    desc: '门诊诊断明细跨库同步（PostgreSQL 直连，模拟数据）'
  },
  outpatient_diag_conn: {
    label: '门诊诊断同步（连接档案）',
    desc: '门诊诊断明细跨库同步（引用连接档案）'
  },
  map_outpatient_diag: {
    label: '门诊诊断字段映射',
    desc: '门诊诊断明细映射到标准化目标表（性别/区划转标准名称，金额转 numeric）'
  },
  outpatient_diag_map: {
    label: '门诊诊断字段映射',
    desc: '门诊诊断明细映射到标准化目标表（性别/区划转标准名称，金额转 numeric）'
  },
  dm_visit_dept: {
    label: '科室就诊汇总',
    desc: '企业模型：按科室汇总就诊次数与金额（来自门诊诊断明细）'
  },
  dws_visit_dept_diag: {
    label: '科室诊断汇总',
    desc: '轻度汇总：门诊诊断按科室 × 诊断汇总就诊次数与金额'
  },
  dwm_visit_lab: {
    label: '就诊检验融合',
    desc: '融合宽表：门诊诊断与血常规按患者（patient_key = vid）关联，保留检验明细行'
  },
  dwa_dept_lab: {
    label: '科室检验汇总',
    desc: '中度汇总：在融合宽表上按科室汇总血常规指标（hgb 均值 / 最高 / 最低）'
  },
  indicator_demo: {
    label: '检验指标构建',
    desc: '指标开发演示：自造规则表 + 模拟检验数据，与真实病种无关'
  }
}

function rawName(name?: string | null): string {
  return name == null ? '' : String(name).trim()
}

function stripSchema(name: string): string {
  const dot = name.lastIndexOf('.')
  const tail = dot >= 0 ? name.slice(dot + 1) : name
  return tail.replace(/^["`]|["`]$/g, '').trim()
}

function lookupTable(name?: string | null): { key: string; meta: TableMeta } | null {
  const raw = rawName(name)
  if (!raw) return null
  const key = stripSchema(raw).toLowerCase()
  const meta = TABLE_META[key]
  return meta ? { key, meta } : null
}

export function tableMeta(name?: string | null): TableMeta | null {
  const hit = lookupTable(name)
  return hit ? { ...hit.meta } : null
}

export function tableLabel(name?: string | null): string {
  const raw = rawName(name)
  if (!raw) return '—'
  return lookupTable(raw)?.meta.label ?? raw
}

export function tableSub(name?: string | null): string {
  return lookupTable(name)?.key ?? ''
}

export function isInternalTable(name?: string | null): boolean {
  const hit = lookupTable(name)
  if (hit) return hit.meta.internal === true
  const key = stripSchema(rawName(name)).toLowerCase()
  return key.startsWith('ctl_') || key.startsWith('std_')
}

export function jobLabel(id?: string | null): string {
  const key = rawName(id)
  if (!key) return '—'
  return (JOB_META[key] ?? JOB_META[key.toLowerCase()])?.label ?? key
}

export function jobDesc(id?: string | null): string {
  const key = rawName(id)
  if (!key) return ''
  return (JOB_META[key] ?? JOB_META[key.toLowerCase()])?.desc ?? ''
}
