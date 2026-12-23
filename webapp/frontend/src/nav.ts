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
  admin?: boolean
}

export interface ModuleDef {
  key: string
  label: string
  icon: Component
  items: NavItem[]
  admin?: boolean
}

export interface PageEntry {
  path: string
  label: string
  moduleKey: string
  moduleLabel: string
  keywords: string[]
}

export const PAGE_KEYWORDS: Record<string, string[]> = {
  '/': ['首页', '总览', '状态', '看板', '连接数', '作业数', '最近批次', '最近写入', '快捷入口'],
  '/studio': ['开发工作台', '工作流', 'DAG', '流程', '依赖', '作业拓扑', '画布'],
  '/indicators': ['指标', '指标开发', '规则表', 'CRF', '探查', '提取', '方案', '装载', '校验'],
  '/mapping': ['字段', '字段映射', '映射', '类型转换', '码值', '建表', 'DDL', '同步'],
  '/jobs': ['同步', '预检', '运行', '作业', 'yaml', '立即执行', '源表', '目标表', '写模式'],
  '/connections': ['数据连接', '连接', '数据源', '数据库', 'PostgreSQL', 'MySQL', '密码', '测试连接'],
  '/runs': ['运行记录', '批次', '分片', '对账', '四层对账', '失败', '错误', '日志', '详情'],
  '/schedule': ['作业调度', '调度', '定时', 'cron', '计划', '定时任务', '调度记录'],
  '/tasks': ['任务队列', '任务', '队列', '异步', '排队', '日志', 'worker', '进度'],
  '/catalog': ['数仓目录', '目录', '表', '字段', '快照', '漂移', '注释', '注释覆盖', '结构'],
  '/quality': ['数据质量', '质量', '规则', '校验', 'PASS', 'WARN', 'FAIL', '非空', '值域', '范围', '唯一', '接口质量'],
  '/metadata': ['元数据', '血缘', '血缘关系', '指标算法', '存储周期', '依赖', '影响分析'],
  '/layers': ['数据分层', '分层', '接口层', '存储层', '轻度', '融合', '中度', '企业模型', '信息子层'],
  '/std': ['数据标准', '标准', '国标', '码表', '码值', '覆盖率', '字段标准', '校验'],
  '/security': ['安全管理', '安全', '分级', '分类', '脱敏', '隐私', 'L1', 'L2', 'L3', 'L4', '敏感'],
  '/users': ['用户管理', '用户', '角色', '账号', '权限', '管理员', '启用', '停用'],
  '/query': ['数据查询', '查询', '取数', 'SQL', '只读', '选表', '字段', '白名单', '1000行'],
  '/report': ['数据报表', '报表', '图表', '看板', '明细', '可视化', '报告'],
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
    key: 'dev',
    label: '数据开发',
    icon: DataBoard,
    items: [
      { label: '开发工作台', path: '/studio', icon: DataBoard },
      { label: '指标开发', path: '/indicators', icon: TrendCharts },
      { label: '字段映射', path: '/mapping', icon: Share }
    ]
  },
  {
    key: 'integ',
    label: '集成与运维',
    icon: Tickets,
    items: [
      { label: '作业', path: '/jobs', icon: Tickets },
      { label: '数据连接', path: '/connections', icon: Connection },
      { label: '运行记录', path: '/runs', icon: List },
      { label: '作业调度', path: '/schedule', icon: Timer },
      { label: '任务队列', path: '/tasks', icon: Clock }
    ]
  },
  {
    key: 'asset',
    label: '资产与治理',
    icon: Collection,
    items: [
      { label: '数仓目录', path: '/catalog', icon: Notebook },
      { label: '数据质量', path: '/quality', icon: CircleCheck },
      { label: '元数据', path: '/metadata', icon: DataAnalysis },
      { label: '数据分层', path: '/layers', icon: Grid },
      { label: '数据标准', path: '/std', icon: Collection },
      { label: '安全管理', path: '/security', icon: Lock }
    ]
  },
  {
    key: 'svc',
    label: '数据服务',
    icon: Search,
    items: [
      { label: '数据查询', path: '/query', icon: Search },
      { label: '数据报表', path: '/report', icon: TrendCharts }
    ]
  },
  {
    key: 'admin',
    label: '系统管理',
    icon: User,
    admin: true,
    items: [
      { label: '用户管理', path: '/users', icon: User, admin: true }
    ]
  }
]

function normalizePath(path: string): string {
  const raw = (path || '/').split(/[?#]/)[0] || '/'
  const withSlash = raw.startsWith('/') ? raw : `/${raw}`
  return withSlash.length > 1 ? withSlash.replace(/\/+$/, '') || '/' : withSlash
}

export function moduleForPath(path: string): ModuleDef | undefined {
  const target = normalizePath(path)
  return modules.find(m => m.items.some(it => it.path === target))
}

export function itemForPath(path: string): NavItem | undefined {
  const target = normalizePath(path)
  for (const m of modules) {
    const hit = m.items.find(it => it.path === target)
    if (hit) return hit
  }
  return undefined
}

export function flatPages(includeAdmin: boolean): PageEntry[] {
  const pages: PageEntry[] = []
  for (const m of modules) {
    for (const it of m.items) {
      if (it.admin && !includeAdmin) continue
      pages.push({
        path: it.path,
        label: it.label,
        moduleKey: m.key,
        moduleLabel: m.label,
        keywords: [...(PAGE_KEYWORDS[it.path] ?? [])]
      })
    }
  }
  return pages
}

export function titleForPath(path: string): string {
  const target = normalizePath(path)
  if (target === '/guide') return '使用指南'
  return itemForPath(target)?.label ?? ''
}