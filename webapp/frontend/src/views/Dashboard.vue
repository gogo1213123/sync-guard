<template>
  <div class="page dashboard-page">
    <section class="hero" aria-labelledby="dashboard-hero-title">
      <div class="hero-copy">
        <div class="eyebrow">医疗数据跨库同步</div>
        <h1 id="dashboard-hero-title">把源库数据可靠地同步到目标库</h1>
        <p class="hero-desc">通过分片同步提升大表迁移效率，支持断点续跑、四层对账与按批次回滚，让每一次跨库同步都清楚、可控、可验证。</p>
        <div class="hero-actions">
          <el-button type="primary" size="large" @click="router.push('/jobs')">
            开始一次同步
            <el-icon class="el-icon--right"><ArrowRight /></el-icon>
          </el-button>
          <el-button size="large" @click="router.push('/runs')">查看运行记录</el-button>
        </div>
      </div>

      <div class="hero-flow" aria-label="一次同步的四个步骤">
        <div class="flow-title">一次同步的四个步骤</div>
        <div class="flow-steps">
          <router-link
            v-for="(step, index) in flowSteps"
            :key="step.title"
            :to="step.to"
            class="flow-step"
          >
            <span class="flow-num">{{ index + 1 }}</span>
            <span class="flow-copy">
              <b>{{ step.title }}</b>
              <small>{{ step.desc }}</small>
            </span>
            <el-icon class="flow-go" :size="12"><ArrowRight /></el-icon>
          </router-link>
        </div>
      </div>
    </section>

    <div v-if="notice" class="notice-row">
      <el-alert :title="notice" :type="noticeType" :closable="false" show-icon />
      <el-button size="small" :loading="loading" @click="load">重试</el-button>
    </div>

    <div class="status-grid">
      <router-link to="/connections" class="status-card" title="查看数据连接">
        <div class="status-head">
          <span class="status-icon"><el-icon :size="14"><Connection /></el-icon></span>
          <span>数据源</span>
          <el-icon class="status-go" :size="13"><ArrowRight /></el-icon>
        </div>
        <div class="status-value">
          {{ initialPending || failed.connections ? '—' : stats.connections }}
          <small v-if="!initialPending && !failed.connections">个</small>
        </div>
        <div class="status-sub">{{ failed.connections ? '数据连接加载失败' : '已登记数据连接' }}</div>
      </router-link>

      <router-link to="/jobs" class="status-card" title="查看可用作业">
        <div class="status-head">
          <span class="status-icon"><el-icon :size="14"><Tickets /></el-icon></span>
          <span>可用作业</span>
          <el-icon class="status-go" :size="13"><ArrowRight /></el-icon>
        </div>
        <div class="status-value">
          {{ initialPending || failed.jobs ? '—' : stats.jobs }}
          <small v-if="!initialPending && !failed.jobs">个</small>
        </div>
        <div v-if="!initialPending && !failed.jobs && jobBreakdown.length" class="status-breakdown">
          <span v-for="part in jobBreakdown" :key="part.type">{{ part.label }} {{ part.count }}</span>
        </div>
        <div v-else class="status-sub">
          {{ failed.jobs ? '作业列表加载失败' : initialPending ? '正在读取作业…' : stats.jobs ? '存在未分类或配置异常作业' : '暂无可用作业' }}
        </div>
      </router-link>

      <router-link to="/runs" class="status-card" title="查看运行记录">
        <div class="status-head">
          <span class="status-icon"><el-icon :size="14"><Clock /></el-icon></span>
          <span>最近同步</span>
          <el-icon class="status-go" :size="13"><ArrowRight /></el-icon>
        </div>
        <template v-if="lastRun && !failed.runs">
          <div class="status-runline">
            <el-tag size="small" :type="runStatusType(lastRun.status)">{{ runStatusLabel(lastRun.status) }}</el-tag>
            <span class="status-job" :title="lastRun.job">{{ lastJobLabel }}</span>
          </div>
          <div class="status-sub" :title="lastRunTimeText">{{ lastRunTimeText }}</div>
        </template>
        <template v-else>
          <div class="status-value status-value-empty">{{ failed.runs || initialPending ? '—' : '暂无记录' }}</div>
          <div class="status-sub">
            {{ failed.runs ? '运行记录加载失败' : initialPending ? '正在读取最近同步…' : '完成一次同步后在此显示结果' }}
          </div>
        </template>
      </router-link>
    </div>

    <div class="main-grid">
      <div class="main-col">
        <section class="panel sync-panel">
          <div class="panel-head">
            <div>
              <h2>最近一次同步</h2>
              <span class="panel-sub">最新批次的写入、耗时与对账入口</span>
            </div>
            <router-link to="/runs" class="text-link">全部运行记录 <el-icon :size="12"><ArrowRight /></el-icon></router-link>
          </div>

          <div v-if="lastRun" class="latest-body">
            <div class="latest-top">
              <div class="latest-job">
                <span class="latest-job-name" :title="lastRun.job">{{ lastJobLabel }}</span>
                <el-tag size="small" :type="runStatusType(lastRun.status)">{{ runStatusLabel(lastRun.status) }}</el-tag>
              </div>
              <span class="batch mono" :title="lastRun.batch_id">批次 {{ shortBatchId(lastRun.batch_id) }}</span>
            </div>

            <div class="metric-grid">
              <div class="metric">
                <span>写入行数</span>
                <b>{{ formatRows(lastRun.rows_written) }}</b>
              </div>
              <div class="metric">
                <span>耗时</span>
                <b>{{ formatDuration(lastRun.wall_seconds) }}</b>
              </div>
              <div class="metric">
                <span>开始时间</span>
                <b class="metric-time">{{ formatDateTime(lastRun.started_at) }}</b>
              </div>
            </div>

            <div class="latest-foot">
              <span class="latest-note">在运行记录中查看分片明细与四层对账结果</span>
              <el-button type="primary" plain size="small" @click="router.push('/runs')">
                查看对账
                <el-icon class="el-icon--right"><ArrowRight /></el-icon>
              </el-button>
            </div>
          </div>

          <div v-else class="latest-empty">
            <span class="empty-icon"><el-icon :size="19"><Tickets /></el-icon></span>
            <div class="empty-copy">
              <b>{{ failed.runs ? '运行记录暂时无法读取' : '还没有同步记录' }}</b>
              <p>{{ failed.runs ? '请稍后重试，或直接前往运行记录页查看。' : '先到作业页选择一个作业，完成预检并运行同步。' }}</p>
            </div>
            <el-button type="primary" plain @click="router.push('/jobs')">去选择作业</el-button>
          </div>
        </section>

        <div class="next-row">
          <span class="next-label">下一步</span>
          <router-link v-for="link in nextSteps" :key="link.to" :to="link.to" class="next-link">
            <el-icon :size="14"><component :is="link.icon" /></el-icon>
            <span>{{ link.label }}</span>
            <el-icon class="next-arrow" :size="11"><ArrowRight /></el-icon>
          </router-link>
        </div>
      </div>

      <aside class="side-panel">
        <section class="side-section">
          <div class="side-head">
            <h2>常用入口</h2>
          </div>
          <div class="quick-grid">
            <router-link v-for="link in quickLinks" :key="link.to" :to="link.to" class="quick-link">
              <span class="quick-icon"><el-icon :size="14"><component :is="link.icon" /></el-icon></span>
              <span class="quick-label">{{ link.label }}</span>
              <el-icon class="quick-arrow" :size="12"><ArrowRight /></el-icon>
            </router-link>
          </div>
        </section>

        <section class="side-section recent-section">
          <div class="side-head">
            <h2>最近使用</h2>
            <span v-if="recentPages.length" class="side-count">最多 5 条</span>
          </div>
          <div v-if="recentPages.length" class="recent-list">
            <router-link v-for="page in recentPages" :key="page.path" :to="page.path" class="recent-item">
              <span class="recent-main">
                <b>{{ page.label }}</b>
                <small v-if="page.moduleLabel">{{ page.moduleLabel }}</small>
              </span>
              <el-icon class="recent-arrow" :size="12"><ArrowRight /></el-icon>
            </router-link>
          </div>
          <p v-else class="recent-empty">打开过的页面会出现在这里，方便继续任务。</p>
        </section>
      </aside>
    </div>

    <footer class="env-line" aria-label="运行环境">
      <span class="env-item"><i class="env-dot" />本地部署</span>
      <span class="env-item">数据库 PostgreSQL</span>
      <span class="env-item">地址 <span class="mono">127.0.0.1</span></span>
      <span class="env-item">当前角色 {{ roleText }}</span>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  CircleCheck,
  Clock,
  Connection,
  List,
  Notebook,
  Tickets
} from '@element-plus/icons-vue'
import { api } from '@/api'
import { jobLabel } from '@/domainNames'
import {
  formatDateTime,
  jobTypeLabel,
  roleLabel,
  runStatusLabel,
  runStatusType
} from '@/labels'
import { useAuth } from '@/stores/auth'

interface RecentPage {
  path: string
  label: string
  moduleLabel: string
  ts: number
}

const RECENT_STORAGE_KEY = 'sg-recent-pages'
const RECENT_LIMIT = 5
const JOB_BREAKDOWN_TYPES = ['sync', 'aggregate', 'join'] as const

const router = useRouter()
const auth = useAuth()

const loading = ref(false)
const loaded = ref(false)
const notice = ref('')
const failed = reactive({ connections: false, jobs: false, runs: false })
const connections = ref<any[]>([])
const jobs = ref<any[]>([])
const runs = ref<any[]>([])
const recentPages = ref<RecentPage[]>([])

const roleText = computed(() => roleLabel(auth.user?.role))
const initialPending = computed(() => loading.value && !loaded.value)
const noticeType = computed<'warning' | 'error'>(() =>
  failed.connections && failed.jobs && failed.runs ? 'error' : 'warning'
)

const availableJobs = computed(() =>
  jobs.value.filter((job: any) => {
    const type = String(job?.type || 'sync')
    return type !== 'mapping' && type !== 'indicator' && type !== 'broken'
  })
)

const stats = computed(() => ({
  connections: connections.value.length,
  jobs: availableJobs.value.length
}))

const jobBreakdown = computed(() => {
  const counts: Record<string, number> = {}
  for (const job of availableJobs.value) {
    const type = String(job?.type || 'sync')
    counts[type] = (counts[type] || 0) + 1
  }
  return JOB_BREAKDOWN_TYPES
    .map(type => ({ type, label: jobTypeLabel(type), count: counts[type] || 0 }))
    .filter(part => part.count > 0)
})

const lastRun = computed<any>(() => runs.value[0] || null)
const lastJobLabel = computed(() => {
  if (!lastRun.value) return '—'
  const id = lastRun.value.job
  const label = jobLabel(id)
  if (label !== id) return label
  return jobs.value.some((job: any) => job.id === id) ? String(id || '—') : '历史同步批次'
})
const lastRunTimeText = computed(() =>
  lastRun.value ? relativeTimeText(lastRun.value.started_at) : '—'
)

const flowSteps = [
  { to: '/jobs', title: '选择作业', desc: '确认源表与目标表' },
  { to: '/jobs', title: '预检', desc: '检查连接与表结构' },
  { to: '/jobs', title: '运行同步', desc: '分片执行，可续跑' },
  { to: '/runs', title: '对账', desc: '四层核对结果' }
]

const nextSteps = [
  { to: '/connections', label: '配置数据连接', icon: Connection },
  { to: '/catalog', label: '查看数据表', icon: Notebook },
  { to: '/quality', label: '数据质量', icon: CircleCheck }
]

const quickLinks = [
  { to: '/connections', label: '数据连接', icon: Connection },
  { to: '/runs', label: '运行记录', icon: List },
  { to: '/catalog', label: '数据表', icon: Notebook },
  { to: '/quality', label: '数据质量', icon: CircleCheck }
]

function formatCount(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return String(value)
  return n.toLocaleString('zh-CN')
}

function formatRows(value: unknown): string {
  const text = formatCount(value)
  return text === '—' ? text : `${text} 行`
}

function formatDuration(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return String(value)
  const text = Number.isInteger(n) ? String(n) : n.toFixed(1).replace(/\.0$/, '')
  return `${text} 秒`
}

function shortBatchId(id?: string | null): string {
  if (!id) return '—'
  if (id.length <= 16) return id
  return `${id.slice(0, 9)}…${id.slice(-4)}`
}

function relativeTime(value?: string | Date | null): string {
  if (!value) return ''
  const d = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  const diff = Math.max(0, Date.now() - d.getTime())
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  if (diff < 7 * 86_400_000) return `${Math.floor(diff / 86_400_000)} 天前`
  return ''
}

function relativeTimeText(value?: string | Date | null): string {
  const abs = formatDateTime(value)
  if (abs === '—') return abs
  const rel = relativeTime(value)
  return rel ? `${rel} · ${abs}` : abs
}

function loadRecentPages() {
  try {
    const raw = localStorage.getItem(RECENT_STORAGE_KEY)
    if (!raw) {
      recentPages.value = []
      return
    }
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) {
      recentPages.value = []
      return
    }
    const entries = parsed
      .filter((item: any) =>
        item && typeof item.path === 'string' && item.path && typeof item.label === 'string' && item.label
      )
      .map((item: any) => ({
        path: String(item.path),
        label: String(item.label),
        moduleLabel: typeof item.moduleLabel === 'string' ? item.moduleLabel : '',
        ts: typeof item.ts === 'number' ? item.ts : (Date.parse(String(item.ts || '')) || 0)
      }))
      .sort((a, b) => b.ts - a.ts)

    const seen = new Set<string>()
    const unique: RecentPage[] = []
    for (const entry of entries) {
      if (seen.has(entry.path)) continue
      seen.add(entry.path)
      unique.push(entry)
      if (unique.length >= RECENT_LIMIT) break
    }
    recentPages.value = unique
  } catch {
    recentPages.value = []
  }
}

async function load() {
  loadRecentPages()
  loading.value = true
  notice.value = ''
  failed.connections = false
  failed.jobs = false
  failed.runs = false

  try {
    const [c, j, r] = await Promise.allSettled([
      api<any>('/connections'),
      api<any>('/jobs'),
      api<any>('/runs?limit=5')
    ])
    const issues: string[] = []

    if (c.status === 'fulfilled') {
      connections.value = Array.isArray(c.value?.items) ? c.value.items : []
    } else {
      connections.value = []
      failed.connections = true
      issues.push('数据连接加载失败')
    }

    if (j.status === 'fulfilled') {
      jobs.value = Array.isArray(j.value?.items) ? j.value.items : []
    } else {
      jobs.value = []
      failed.jobs = true
      issues.push('作业列表加载失败')
    }

    if (r.status === 'fulfilled') {
      runs.value = Array.isArray(r.value?.items) ? r.value.items : []
      if (r.value?.warning) issues.push(`运行记录：${String(r.value.warning)}`)
    } else {
      runs.value = []
      failed.runs = true
      issues.push('运行记录加载失败')
    }

    notice.value = issues.join('；')
    loaded.value = true
  } catch (e: any) {
    failed.connections = true
    failed.jobs = true
    failed.runs = true
    notice.value = e?.message || '首页数据加载失败'
    loaded.value = true
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>
<style scoped>
.dashboard-page {
  padding-bottom: 24px;
}

.hero {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1.12fr) minmax(330px, .88fr);
  gap: 22px;
  align-items: center;
  margin-bottom: 14px;
  padding: 22px 24px;
  overflow: hidden;
  border: 1px solid var(--sg-line);
  border-radius: 16px;
  background:
    radial-gradient(520px 180px at 100% 0%, var(--sg-primary-soft), transparent 72%),
    var(--sg-panel);
  box-shadow: var(--sg-shadow);
}

.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--sg-primary);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: .4px;
}

.eyebrow::before {
  content: '';
  width: 16px;
  height: 2px;
  border-radius: 2px;
  background: var(--sg-primary);
}

.hero h1 {
  margin: 8px 0;
  color: var(--sg-text);
  font-size: clamp(23px, 2.1vw, 28px);
  font-weight: 750;
  line-height: 1.3;
  letter-spacing: .1px;
}

.hero-desc {
  margin: 0;
  max-width: 620px;
  color: var(--sg-text-2);
  font-size: 13.5px;
  line-height: 1.75;
}

.hero-actions {
  margin-top: 15px;
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}

.hero-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.hero-actions :deep(.el-button) {
  height: 38px;
  padding: 0 16px;
}

.hero-flow {
  min-width: 0;
  padding: 13px 15px;
  border: 1px solid var(--sg-line);
  border-radius: 12px;
  background: var(--sg-panel-2);
}

.flow-title {
  margin-bottom: 6px;
  color: var(--sg-muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: .2px;
}

.flow-steps {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.flow-step {
  min-height: 33px;
  padding: 0 6px;
  display: flex;
  align-items: center;
  gap: 9px;
  border-radius: 8px;
  color: var(--sg-text);
  text-decoration: none;
  transition: background .15s ease;
}

.flow-step:hover {
  background: var(--sg-bg-soft);
}

.flow-num {
  width: 20px;
  height: 20px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
  font-size: 11px;
  font-weight: 700;
}

.flow-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}

.flow-copy b {
  font-size: 12.5px;
  font-weight: 600;
}

.flow-copy small {
  margin-top: 1px;
  color: var(--sg-muted);
  font-size: 10.5px;
}

.flow-go {
  flex: none;
  margin-left: auto;
  color: var(--sg-muted);
  opacity: .5;
  transition: color .15s ease, opacity .15s ease, transform .15s ease;
}

.flow-step:hover .flow-go {
  color: var(--sg-primary);
  opacity: 1;
  transform: translateX(2px);
}

.notice-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.notice-row :deep(.el-alert) {
  flex: 1;
  min-width: 0;
}

.status-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}

.status-card {
  min-width: 0;
  min-height: 108px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--sg-line);
  border-radius: 12px;
  background: var(--sg-panel);
  color: inherit;
  text-decoration: none;
  transition: border-color .15s ease, transform .15s ease, box-shadow .15s ease;
}

.status-card:hover {
  border-color: var(--sg-line-strong);
  transform: translateY(-1px);
  box-shadow: var(--sg-shadow);
}

.status-head {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--sg-muted);
  font-size: 12px;
  font-weight: 500;
}

.status-icon {
  width: 24px;
  height: 24px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 7px;
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
}

.status-go {
  flex: none;
  margin-left: auto;
  color: var(--sg-muted);
  opacity: .55;
  transition: color .15s ease, opacity .15s ease, transform .15s ease;
}

.status-card:hover .status-go {
  color: var(--sg-primary);
  opacity: 1;
  transform: translateX(2px);
}

.status-value {
  margin-top: 8px;
  display: flex;
  align-items: baseline;
  gap: 4px;
  color: var(--sg-text);
  font-size: 23px;
  font-weight: 700;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}

.status-value small {
  color: var(--sg-muted);
  font-size: 11.5px;
  font-weight: 500;
}

.status-value-empty {
  min-height: 27px;
  align-items: center;
  color: var(--sg-muted);
  font-size: 16px;
  font-weight: 600;
}

.status-runline {
  margin-top: 8px;
  min-width: 0;
  min-height: 27px;
  display: flex;
  align-items: center;
  gap: 7px;
}

.status-runline :deep(.el-tag) {
  flex: none;
}

.status-job {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-text);
  font-size: 13.5px;
  font-weight: 600;
}

.status-sub {
  margin-top: auto;
  padding-top: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-muted);
  font-size: 11.5px;
  line-height: 1.4;
}

.status-breakdown {
  margin-top: auto;
  padding-top: 5px;
  display: flex;
  flex-wrap: wrap;
  gap: 2px 9px;
  color: var(--sg-muted);
  font-size: 11.5px;
  line-height: 1.35;
}

.main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.62fr) minmax(280px, .88fr);
  gap: 14px;
  align-items: start;
}

.main-col {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.panel,
.side-panel {
  border: 1px solid var(--sg-line);
  border-radius: 14px;
  background: var(--sg-panel);
}

.sync-panel {
  padding: 15px 17px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.panel-head h2,
.side-head h2 {
  margin: 0;
  color: var(--sg-text);
  font-size: 14px;
  font-weight: 700;
}

.panel-sub {
  display: block;
  margin-top: 3px;
  color: var(--sg-muted);
  font-size: 11.5px;
}

.text-link {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--sg-primary);
  font-size: 12px;
  text-decoration: none;
  white-space: nowrap;
}

.text-link:hover {
  text-decoration: underline;
}

.latest-body {
  margin-top: 12px;
}

.latest-top {
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.latest-job {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}

.latest-job-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-text);
  font-size: 16px;
  font-weight: 700;
}

.latest-job :deep(.el-tag) {
  flex: none;
}

.batch {
  flex: none;
  color: var(--sg-muted);
  font-size: 11.5px;
}

.metric-grid {
  margin-top: 12px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border: 1px solid var(--sg-line);
  border-radius: 10px;
  background: var(--sg-panel-2);
}

.metric {
  min-width: 0;
  padding: 9px 13px;
}

.metric + .metric {
  border-left: 1px solid var(--sg-line);
}

.metric span {
  display: block;
  color: var(--sg-muted);
  font-size: 11px;
}

.metric b {
  display: block;
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-text);
  font-size: 16px;
  font-weight: 700;
  line-height: 1.3;
  font-variant-numeric: tabular-nums;
}

.metric .metric-time {
  font-size: 12.5px;
  font-weight: 600;
}

.latest-foot {
  margin-top: 11px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.latest-note {
  color: var(--sg-muted);
  font-size: 11.5px;
  line-height: 1.45;
}

.latest-empty {
  margin-top: 12px;
  min-height: 106px;
  padding: 14px;
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px dashed var(--sg-line-strong);
  border-radius: 11px;
  background: var(--sg-panel-2);
}

.empty-icon {
  width: 36px;
  height: 36px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 10px;
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
}

.empty-copy {
  flex: 1;
  min-width: 0;
}

.empty-copy b {
  display: block;
  color: var(--sg-text);
  font-size: 13.5px;
}

.empty-copy p {
  margin: 3px 0 0;
  color: var(--sg-muted);
  font-size: 12px;
  line-height: 1.5;
}

.next-row {
  min-height: 42px;
  padding: 7px 11px;
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  border: 1px solid var(--sg-line);
  border-radius: 12px;
  background: var(--sg-panel);
}

.next-label {
  margin-right: 4px;
  color: var(--sg-text-2);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.next-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 7px;
  border-radius: 7px;
  color: var(--sg-text-2);
  font-size: 12px;
  text-decoration: none;
  white-space: nowrap;
  transition: background .15s ease, color .15s ease;
}

.next-link:hover {
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
}

.next-arrow {
  opacity: .5;
}

.next-link:hover .next-arrow {
  opacity: 1;
}

.side-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.side-section {
  padding: 14px 15px;
}

.side-section + .side-section {
  border-top: 1px solid var(--sg-line);
}

.side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.side-count {
  color: var(--sg-muted);
  font-size: 11px;
}

.quick-grid {
  margin-top: 9px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.quick-link {
  min-width: 0;
  min-height: 36px;
  padding: 6px 7px;
  display: flex;
  align-items: center;
  gap: 7px;
  border: 1px solid var(--sg-line);
  border-radius: 9px;
  background: var(--sg-panel-2);
  color: var(--sg-text-2);
  font-size: 12px;
  text-decoration: none;
  transition: border-color .15s ease, background .15s ease, color .15s ease;
}

.quick-link:hover {
  border-color: var(--sg-line-strong);
  background: var(--sg-bg-soft);
  color: var(--sg-text);
}

.quick-icon {
  width: 23px;
  height: 23px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 6px;
  background: var(--sg-panel);
  color: var(--sg-primary);
}

.quick-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.quick-arrow {
  flex: none;
  margin-left: auto;
  color: var(--sg-muted);
  opacity: .5;
}

.quick-link:hover .quick-arrow {
  color: var(--sg-primary);
  opacity: 1;
}

.recent-section {
  flex: 1;
}

.recent-list {
  margin-top: 7px;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.recent-item {
  min-height: 30px;
  padding: 5px 7px;
  display: flex;
  align-items: center;
  gap: 8px;
  border-radius: 8px;
  color: var(--sg-text);
  text-decoration: none;
  transition: background .15s ease;
}

.recent-item:hover {
  background: var(--sg-bg-soft);
}

.recent-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.recent-main b {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-text-2);
  font-size: 12.5px;
  font-weight: 600;
}

.recent-main small {
  flex: none;
  color: var(--sg-muted);
  font-size: 10.5px;
}

.recent-arrow {
  flex: none;
  color: var(--sg-muted);
  opacity: .5;
}

.recent-item:hover .recent-arrow {
  color: var(--sg-primary);
  opacity: 1;
}

.recent-empty {
  margin: 9px 0 0;
  color: var(--sg-muted);
  font-size: 12px;
  line-height: 1.55;
}

.env-line {
  margin-top: 14px;
  padding-top: 10px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 18px;
  border-top: 1px solid var(--sg-line);
  color: var(--sg-muted);
  font-size: 11.5px;
}

.env-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}

.env-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--sg-accent);
  box-shadow: 0 0 0 3px var(--sg-accent-soft);
}

.flow-step:focus-visible,
.status-card:focus-visible,
.text-link:focus-visible,
.next-link:focus-visible,
.quick-link:focus-visible,
.recent-item:focus-visible {
  outline: 2px solid var(--sg-primary);
  outline-offset: 2px;
}

@media (max-width: 1180px) {
  .hero {
    grid-template-columns: 1fr;
    gap: 14px;
  }

  .flow-steps {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 2px 8px;
  }
}

@media (max-width: 1080px) {
  .main-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 820px) {
  .status-grid {
    grid-template-columns: 1fr;
  }

  .status-card {
    min-height: 96px;
  }

  .metric-grid {
    grid-template-columns: 1fr;
  }

  .metric + .metric {
    border-left: 0;
    border-top: 1px solid var(--sg-line);
  }

  .latest-foot {
    align-items: flex-start;
    flex-direction: column;
  }
}

@media (max-width: 640px) {
  .hero {
    padding: 18px;
  }

  .flow-steps {
    grid-template-columns: 1fr;
  }

  .latest-top {
    align-items: flex-start;
    flex-direction: column;
    gap: 5px;
  }

  .quick-grid {
    grid-template-columns: 1fr;
  }

  .latest-empty {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
