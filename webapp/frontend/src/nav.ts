import type { Component } from 'vue'
import {
  CircleCheck,
  Clock,
  Collection,
  Connection,
  DataAnalysis,
  DataBoard,
  Grid,
  List,
  Lock,
  Notebook,
  Odometer,
  Search,
  Share,
  Tickets,
  Timer,
  TrendCharts,
  User
} from '@element-plus/icons-vue'

export interface NavItem {
  label: string
  path: string
  icon: Component
  desc?: string
  admin?: boolean
}

export interface ModuleDef {
  key: string
  label: string
  icon: Component
  items: NavItem[]
  admin?: boolean
}

export interface AdvancedGroup {
  key: string
  label: string
  icon: Component
  desc: string
  admin?: boolean
  items: NavItem[]
}

export interface PageEntry {
  path: string
  label: string
  moduleKey: string
  moduleLabel: string
  keywords: string[]
  groupLabel?: string
}

export const PAGE_KEYWORDS: Record<string, string[]> = {
  '/': ['首页', '总览', '同步', '预检', '对账', '数据源', '作业', '最近同步', '状态', '看板'],
  '/more': ['更多功能', '工具', '开发', '调度', '治理', '查询', '报表'],
  '/studio': ['开发工作台', '工作流', 'DAG', '流程', '依赖', '作业拓扑', '画布', '数据开发'],
  '/indicators': ['指标', '指标开发', '规则表', 'CRF', '探查', '提取', '方案', '装载', '校验', '数据开发'],
  '/mapping': ['字段', '字段映射', '映射', '类型转换', '码值', '建表', 'DDL', '同步', '数据开发'],
  '/jobs': ['同步', '预检', '运行', '作业', 'yaml', '立即执行', '源表', '目标表', '写模式'],
  '/connections': ['数据连接', '连接', '数据源', '数据库', 'PostgreSQL', 'MySQL', '密码', '测试连接'],
  '/runs': ['运行记录', '批次', '分片', '对账', '四层对账', '失败', '错误', '日志', '详情'],
  '/schedule': ['作业调度', '调度', '定时', 'cron', '计划', '定时任务', '调度记录', '运维'],
  '/tasks': ['任务队列', '任务', '队列', '异步', '排队', '日志', 'worker', '进度', '运维'],
  '/catalog': ['数据表', '数仓目录', '目录', '表', '字段', '快照', '漂移', '注释', '注释覆盖', '结构'],
  '/quality': ['数据质量', '质量', '规则', '校验', 'PASS', 'WARN', 'FAIL', '非空', '值域', '范围', '唯一', '接口质量'],
  '/metadata': ['元数据', '血缘', '血缘关系', '指标算法', '存储周期', '依赖', '影响分析', '数据治理'],
  '/layers': ['数据分层', '分层', '接口层', '存储层', '轻度', '融合', '中度', '企业模型', '信息子层', '数据治理'],
  '/std': ['数据标准', '标准', '国标', '码表', '码值', '覆盖率', '字段标准', '校验', '数据治理'],
  '/security': ['安全管理', '安全', '分级', '分类', '脱敏', '隐私', 'L1', 'L2', 'L3', 'L4', '敏感', '数据治理'],
  '/users': ['用户管理', '用户', '角色', '账号', '权限', '管理员', '启用', '停用', '系统管理'],
  '/query': ['数据查询', '查询', '取数', 'SQL', '只读', '选表', '字段', '白名单', '1000行', '数据服务'],
  '/report': ['数据报表', '报表', '图表', '看板', '明细', '可视化', '报告', '数据服务'],
  '/guide': ['使用指南', '指南', '帮助', '上手', '教程', '名词解释', '常见任务'],
  '/login': ['登录', '账号']
}

export const modules: ModuleDef[] = [
  {
    key: 'home',
    label: '首页',
    icon: Odometer,
    items: [
      { label: '首页', path: '/', icon: Odometer }
    ]
  },
  {
    key: 'sync',
    label: '同步作业',
    icon: Tickets,
    items: [
      { label: '作业', path: '/jobs', icon: Tickets },
      { label: '运行记录', path: '/runs', icon: List },
      { label: '数据连接', path: '/connections', icon: Connection }
    ]
  },
  {
    key: 'asset',
    label: '数据资产',
    icon: Collection,
    items: [
      { label: '数据表', path: '/catalog', icon: Notebook },
      { label: '数据质量', path: '/quality', icon: CircleCheck }
    ]
  },
  {
    key: 'more',
    label: '更多功能',
    icon: Grid,
    items: [
      { label: '更多功能', path: '/more', icon: Grid }
    ]
  }
]

export const advancedGroups: AdvancedGroup[] = [
  {
    key: 'dev',
    label: '数据开发',
    icon: DataBoard,
    desc: '配置加工流程、指标与字段映射',
    items: [
      { label: '开发工作台', path: '/studio', icon: DataBoard, desc: '依赖图 + 直接预检/运行；可按依赖顺序跑整条工作流' },
      { label: '指标开发', path: '/indicators', icon: TrendCharts, desc: '从规则表生成指标作业并校验' },
      { label: '字段映射', path: '/mapping', icon: Share, desc: '配置源列到目标列的类型与码值' }
    ]
  },
  {
    key: 'ops',
    label: '运维与调度',
    icon: Timer,
    desc: '管理定时计划与异步任务',
    items: [
      { label: '作业调度', path: '/schedule', icon: Timer, desc: '按定时计划自动执行作业' },
      { label: '任务队列', path: '/tasks', icon: Clock, desc: '查看异步任务进度与日志' }
    ]
  },
  {
    key: 'governance',
    label: '数据治理',
    icon: DataAnalysis,
    desc: '查看血缘、分层、标准与安全',
    items: [
      { label: '元数据', path: '/metadata', icon: DataAnalysis, desc: '查看表血缘、依赖与存储周期' },
      { label: '数据分层', path: '/layers', icon: Grid, desc: '了解接口层到信息子层的数据流向' },
      { label: '数据标准', path: '/std', icon: Collection, desc: '管理国标码表与字段标准校验' },
      { label: '安全管理', path: '/security', icon: Lock, desc: '配置字段分级分类与脱敏' }
    ]
  },
  {
    key: 'service',
    label: '数据服务',
    icon: Search,
    desc: '只读取数与固定报表',
    items: [
      { label: '数据查询', path: '/query', icon: Search, desc: '选表勾字段，只读取数' },
      { label: '数据报表', path: '/report', icon: TrendCharts, desc: '查看固定报表的图表与明细' }
    ]
  },
  {
    key: 'admin',
    label: '系统管理',
    icon: User,
    desc: '管理平台账号与权限（仅管理员）',
    admin: true,
    items: [
      { label: '用户管理', path: '/users', icon: User, desc: '管理账号、角色与启停状态', admin: true }
    ]
  }
]

function normalizePath(path: string): string {
  const raw = (path || '/').split(/[?#]/)[0] || '/'
  const withSlash = raw.startsWith('/') ? raw : `/${raw}`
  return withSlash.length > 1 ? withSlash.replace(/\/+$/, '') || '/' : withSlash
}

function getMoreModule(): ModuleDef | undefined {
  return modules.find(m => m.key === 'more')
}

function advancedItemForPath(target: string): NavItem | undefined {
  for (const group of advancedGroups) {
    const hit = group.items.find(it => it.path === target)
    if (hit) return hit
  }
  return undefined
}

export function moduleForPath(path: string): ModuleDef | undefined {
  const target = normalizePath(path)
  const direct = modules.find(m => m.items.some(it => it.path === target))
  if (direct) return direct
  if (advancedItemForPath(target)) return getMoreModule()
  return undefined
}

export function itemForPath(path: string): NavItem | undefined {
  const target = normalizePath(path)
  for (const m of modules) {
    const hit = m.items.find(it => it.path === target)
    if (hit) return hit
  }
  return advancedItemForPath(target)
}

export function flatPages(includeAdmin: boolean): PageEntry[] {
  const pages: PageEntry[] = []
  const seen = new Set<string>()
  const moreLabel = getMoreModule()?.label ?? '更多功能'

  const push = (item: NavItem, moduleKey: string, moduleLabel: string, groupLabel?: string) => {
    if (item.admin && !includeAdmin) return
    if (seen.has(item.path)) return
    seen.add(item.path)
    pages.push({
      path: item.path,
      label: item.label,
      moduleKey,
      moduleLabel,
      keywords: [...(PAGE_KEYWORDS[item.path] ?? [])],
      ...(groupLabel ? { groupLabel } : {})
    })
  }

  for (const m of modules) {
    if (m.admin && !includeAdmin) continue
    for (const it of m.items) push(it, m.key, m.label)
  }

  for (const group of advancedGroups) {
    if (group.admin && !includeAdmin) continue
    for (const it of group.items) push(it, 'more', moreLabel, group.label)
  }

  return pages
}

export function titleForPath(path: string): string {
  const target = normalizePath(path)
  if (target === '/guide') return '使用指南'
  return itemForPath(target)?.label ?? ''
}
