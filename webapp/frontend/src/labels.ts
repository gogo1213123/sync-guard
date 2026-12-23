export type SgTagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

export const JOB_TYPE_LABELS: Record<string, string> = {
  sync: '数据同步',
  mapping: '字段映射',
  indicator: '指标开发',
  aggregate: '主题聚合',
  join: '融合关联'
}

export function jobTypeLabel(type?: string | null): string {
  if (!type) return '—'
  return JOB_TYPE_LABELS[type] ?? type
}

export function jobTypeTagType(type?: string | null): SgTagType {
  switch (type) {
    case 'mapping':
      return 'warning'
    case 'indicator':
      return 'primary'
    case 'aggregate':
      return 'success'
    case 'join':
      return 'info'
    case 'sync':
      return 'success'
    default:
      return 'info'
  }
}

export const RUN_STATUS_LABELS: Record<string, string> = {
  committed: '已提交',
  failed: '失败',
  running: '运行中',
  pending: '待运行',
  aborted: '已中止',
  rolled_back: '已回滚',
  data_committed: '数据已落库'
}

export function runStatusLabel(status?: string | null): string {
  if (!status) return '—'
  return RUN_STATUS_LABELS[status] ?? status
}

export function runStatusType(status?: string | null): SgTagType {
  switch (status) {
    case 'committed':
      return 'success'
    case 'failed':
      return 'danger'
    case 'running':
      return 'primary'
    case 'data_committed':
    case 'aborted':
    case 'rolled_back':
      return 'warning'
    case 'pending':
      return 'info'
    default:
      return 'info'
  }
}

export const TASK_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  done: '已完成',
  failed: '失败'
}

export function taskStatusLabel(status?: string | null): string {
  if (!status) return '—'
  return TASK_STATUS_LABELS[status] ?? status
}

export function taskStatusType(status?: string | null): SgTagType {
  switch (status) {
    case 'done':
      return 'success'
    case 'failed':
      return 'danger'
    case 'running':
      return 'primary'
    case 'queued':
      return 'info'
    default:
      return 'info'
  }
}

export const ROLE_LABELS: Record<string, string> = {
  admin: '管理员',
  operator: '操作员',
  viewer: '只读'
}

export function roleLabel(role?: string | null): string {
  if (!role) return '—'
  return ROLE_LABELS[role] ?? role
}

export function formatDateTime(value?: string | Date | null): string {
  if (!value) return '—'
  const d = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}
export const QUALITY_TYPE_LABELS: Record<string, string> = {
  not_null: '非空',
  domain: '值域',
  range: '范围',
  unique: '唯一'
}

export function qualityTypeLabel(type?: string | null): string {
  if (!type) return '—'
  return QUALITY_TYPE_LABELS[type] ?? type
}

export const QUALITY_SEVERITY_LABELS: Record<string, string> = {
  fail: '失败级',
  warn: '警告级'
}

export function qualitySeverityLabel(severity?: string | null): string {
  if (!severity) return '—'
  return QUALITY_SEVERITY_LABELS[severity] ?? severity
}

export const CHECK_STATUS_LABELS: Record<string, string> = {
  PASS: '通过',
  WARN: '警告',
  FAIL: '未通过'
}

export function checkStatusLabel(status?: string | null): string {
  if (!status) return '—'
  return CHECK_STATUS_LABELS[status] ?? status
}

export const SCHEDULE_STATUS_LABELS: Record<string, string> = {
  ok: '成功',
  failed: '失败'
}

export function scheduleStatusLabel(status?: string | null): string {
  if (!status) return '—'
  return SCHEDULE_STATUS_LABELS[status] ?? status
}