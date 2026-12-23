<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>首页</h2>
        <div class="desc">欢迎回来，{{ name }}。先看当前状态，或继续一项任务。</div>
      </div>
      <div class="head-actions">
        <el-button @click="router.push('/guide')">使用指南</el-button>
        <el-button :loading="loading" @click="load">
          <el-icon class="btn-icon"><Refresh /></el-icon>刷新
        </el-button>
        <el-button type="primary" @click="router.push('/jobs')">
          <el-icon class="btn-icon"><Tickets /></el-icon>运行作业
        </el-button>
      </div>
    </div>

    <div class="kpi-grid">
      <router-link to="/connections" class="kpi-card kpi-link" title="查看数据连接">
        <div class="kpi-top">
          <span class="kpi-icon"><el-icon :size="15"><Connection /></el-icon></span>
          <span class="kpi-label">数据连接</span>
        </div>
        <div class="kpi-value">{{ stats.connections }}</div>
        <div class="kpi-sub">已登记数据源</div>
      </router-link>

      <router-link to="/jobs" class="kpi-card kpi-link" title="查看作业列表">
        <div class="kpi-top">
          <span class="kpi-icon"><el-icon :size="15"><Tickets /></el-icon></span>
          <span class="kpi-label">作业配置</span>
        </div>
        <div class="kpi-value">{{ stats.jobs }}</div>
        <div class="kpi-sub kpi-breakdown"><span v-for="part in jobBreakdownParts" :key="part">{{ part }}</span></div>
      </router-link>

      <router-link to="/runs" class="kpi-card kpi-link" title="查看运行记录">
        <div class="kpi-top">
          <span class="kpi-icon"><el-icon :size="15"><Clock /></el-icon></span>
          <span class="kpi-label">最近运行</span>
        </div>
        <div v-if="lastRun" class="kpi-value kpi-run">
          <el-tag size="small" :type="runStatusType(lastRun.status)">{{ runStatusLabel(lastRun.status) }}</el-tag>
          <span class="mono kpi-batch" :title="lastRun.batch_id">{{ shortBatchId(lastRun.batch_id) }}</span>
        </div>
        <div v-else class="kpi-value kpi-empty">暂无批次</div>
        <div class="kpi-sub">最近一次批次</div>
      </router-link>

      <router-link to="/runs" class="kpi-card kpi-link" title="查看最近写入">
        <div class="kpi-top">
          <span class="kpi-icon"><el-icon :size="15"><Document /></el-icon></span>
          <span class="kpi-label">最近写入</span>
        </div>
        <div class="kpi-value">{{ lastRowsText }}</div>
        <div class="kpi-sub">{{ lastElapsedText }}</div>
      </router-link>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 14px" />

    <div class="home-grid">
      <div class="home-col">
        <el-card shadow="never" class="panel-card quick-card">
          <template #header>
            <div class="panel-head">
              <b>快速开始</b>
              <span v-if="!showOnboarding" class="panel-hint">常用任务</span>
            </div>
          </template>

          <div v-if="showOnboarding" class="onboarding">
            <p class="onboarding-note">还没有可用的数据连接和作业，按三步完成首次运行：</p>
            <div class="onboard-flow">
              <router-link to="/connections" class="onboard-step">
                <span class="step-num">1</span>
                <span class="step-text">
                  <b>配置连接</b>
                  <span>登记数据源，先测试连通性</span>
                </span>
              </router-link>
              <el-icon class="onboard-arrow" :size="14"><ArrowRight /></el-icon>
              <router-link to="/jobs" class="onboard-step">
                <span class="step-num">2</span>
                <span class="step-text">
                  <b>预检并运行作业</b>
                  <span>选作业，预检后异步执行</span>
                </span>
              </router-link>
              <el-icon class="onboard-arrow" :size="14"><ArrowRight /></el-icon>
              <router-link to="/runs" class="onboard-step">
                <span class="step-num">3</span>
                <span class="step-text">
                  <b>查看运行记录</b>
                  <span>批次、分片与四层对账</span>
                </span>
              </router-link>
            </div>
          </div>

          <div v-else class="quick-list">
            <router-link v-for="q in quickTasks" :key="q.to" :to="q.to" class="quick-row">
              <span class="quick-icon"><el-icon :size="17"><component :is="q.icon" /></el-icon></span>
              <span class="quick-text">
                <b>{{ q.title }}</b>
                <span>{{ q.desc }}</span>
              </span>
              <el-icon class="quick-arrow" :size="14"><ArrowRight /></el-icon>
            </router-link>
          </div>
        </el-card>

        <el-card shadow="never" class="panel-card runs-card">
          <template #header>
            <div class="panel-head">
              <b>最近运行</b>
              <router-link to="/runs" class="more-link">全部运行记录 →</router-link>
            </div>
          </template>
          <el-table v-if="recentRuns.length" :data="recentRuns" size="small">
            <el-table-column prop="job" label="作业" min-width="140">
              <template #default="{ row }">
                <span class="run-job" :title="row.job">{{ row.job || '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="96">
              <template #default="{ row }">
                <el-tag size="small" :type="runStatusType(row.status)">{{ runStatusLabel(row.status) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="行数" width="96" align="right">
              <template #default="{ row }">{{ formatCount(row.rows_written) }}</template>
            </el-table-column>
            <el-table-column label="耗时" width="88" align="right">
              <template #default="{ row }">{{ formatDuration(row.wall_seconds) }}</template>
            </el-table-column>
            <el-table-column label="开始时间" min-width="170">
              <template #default="{ row }">
                <span class="time-text" :title="row.started_at">{{ formatDateTime(row.started_at) }}</span>
              </template>
            </el-table-column>
          </el-table>
          <div v-else class="empty-state">
            <div>还没有运行记录。运行一个作业后，这里会显示最近批次。</div>
            <router-link to="/jobs" class="inline-link">去运行作业 →</router-link>
          </div>
        </el-card>
      </div>

      <div class="home-col">
        <el-card shadow="never" class="panel-card">
          <template #header>
            <div class="panel-head">
              <b>最近使用</b>
              <span v-if="recentPages.length" class="panel-hint">最多 5 条</span>
            </div>
          </template>
          <div v-if="recentPages.length" class="recent-list">
            <router-link v-for="p in recentPages" :key="p.path" :to="p.path" class="recent-row">
              <span class="recent-main">
                <b>{{ p.label }}</b>
                <span v-if="p.moduleLabel">{{ p.moduleLabel }}</span>
              </span>
              <el-icon class="recent-arrow" :size="13"><ArrowRight /></el-icon>
            </router-link>
          </div>
          <div v-else class="side-empty">
            <p>这里会记住你最近打开的页面，方便继续任务。</p>
            <router-link to="/guide" class="inline-link">查看使用指南 →</router-link>
          </div>
        </el-card>

        <el-card shadow="never" class="panel-card">
          <template #header>
            <div class="panel-head">
              <b>环境</b>
            </div>
          </template>
          <div class="env-list">
            <div class="env-row env-status">
              <span class="status-dot" />
              <span class="env-val">本地部署</span>
            </div>
            <div class="env-row">
              <span class="env-key">数据库</span>
              <span class="env-val">PostgreSQL</span>
            </div>
            <div class="env-row">
              <span class="env-key">地址</span>
              <span class="env-val mono">127.0.0.1</span>
            </div>
            <div class="env-row">
              <span class="env-key">当前角色</span>
              <span class="env-val">{{ roleText }}</span>
            </div>
          </div>
        </el-card>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight, Clock, Connection, Document, List, Refresh, Search, Tickets
} from '@element-plus/icons-vue'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { JOB_TYPE_LABELS, formatDateTime, roleLabel, runStatusLabel, runStatusType } from '@/labels'

interface RecentPage {
  path: string
  label: string
  moduleLabel: string
  ts: number
}

const router = useRouter()
const auth = useAuth()
const loading = ref(false)
const loaded = ref(false)
const warning = ref('')
const connections = ref<any[]>([])
const jobs = ref<any[]>([])
const runs = ref<any[]>([])
const recentPages = ref<RecentPage[]>([])

const name = computed(() => auth.user?.username || '用户')
const roleText = computed(() => roleLabel(auth.user?.role))
const stats = computed(() => ({
  connections: connections.value.length,
  jobs: jobs.value.length
}))

const JOB_TYPE_ORDER = ['sync', 'mapping', 'indicator', 'aggregate', 'join']
const jobBreakdownParts = computed<string[]>(() => {
  if (!jobs.value.length) return ['暂无作业']
  const counts: Record<string, number> = {}
  for (const job of jobs.value) {
    const type = String(job?.type || 'sync')
    counts[type] = (counts[type] || 0) + 1
  }
  const known = JOB_TYPE_ORDER.filter((type) => counts[type])
  const unknown = Object.keys(counts).filter((type) => !JOB_TYPE_ORDER.includes(type))
  return [...known, ...unknown].map((type) => `${JOB_TYPE_LABELS[type] ?? type} ${counts[type]}`)
})

const lastRun = computed<any>(() => runs.value[0] || null)
const recentRuns = computed(() => runs.value.slice(0, 5))
const lastRowsText = computed(() => {
  if (!lastRun.value) return '—'
  return `${formatCount(lastRun.value.rows_written ?? 0)} 行`
})
const lastElapsedText = computed(() => {
  if (!lastRun.value) return '—'
  const duration = formatDuration(lastRun.value.wall_seconds)
  return duration === '—' ? '—' : `耗时 ${duration}`
})
const showOnboarding = computed(() =>
  loaded.value && connections.value.length === 0 && jobs.value.length === 0
)

const quickTasks = [
  { to: '/jobs', title: '运行作业', desc: '选择作业，预检后异步执行并查看日志', icon: Tickets },
  { to: '/runs', title: '查看运行记录', desc: '批次、分片与四层对账', icon: List },
  { to: '/query', title: '数据查询', desc: '选表、勾字段，只读取数', icon: Search }
]

function formatCount(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return String(value)
  return n.toLocaleString('zh-CN')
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

function loadRecentPages() {
  try {
    const raw = localStorage.getItem('sg-recent-pages')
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
        item && typeof item.path === 'string' && item.path && typeof item.label === 'string' && item.label)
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
      if (unique.length >= 5) break
    }
    recentPages.value = unique
  } catch {
    recentPages.value = []
  }
}

async function load() {
  loadRecentPages()
  loading.value = true
  warning.value = ''
  try {
    const [c, j, r] = await Promise.all([
      api<any>('/connections'),
      api<any>('/jobs'),
      api<any>('/runs?limit=5')
    ])
    connections.value = c.items || []
    jobs.value = j.items || []
    runs.value = r.items || []
    warning.value = r.warning || ''
    loaded.value = true
  } catch (e: any) {
    warning.value = e?.message || '加载首页数据失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.head-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.head-actions :deep(.el-button + .el-button) { margin-left: 0; }
.btn-icon { margin-right: 5px; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
.kpi-card {
  display: flex; flex-direction: column;
  padding: 13px 15px 12px; min-width: 0;
  border: 1px solid var(--sg-line); border-radius: var(--sg-radius-sm);
  background: var(--sg-panel);
}
.kpi-link { color: inherit; text-decoration: none; transition: border-color .15s ease, transform .15s ease, box-shadow .15s ease; }
.kpi-link:hover { border-color: var(--sg-line-strong); transform: translateY(-1px); box-shadow: var(--sg-shadow); }
.kpi-link:focus-visible { outline: 2px solid var(--sg-primary); outline-offset: 2px; }
.kpi-top { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.kpi-icon {
  width: 26px; height: 26px; border-radius: 8px; flex: none;
  display: grid; place-items: center;
  background: var(--sg-primary-soft); color: var(--sg-primary);
}
.kpi-label { color: var(--sg-muted); font-size: 12px; font-weight: 500; }
.kpi-value {
  display: flex; align-items: center; min-height: 29px; margin-bottom: 3px;
  color: var(--sg-text); font-size: 23px; font-weight: 700; line-height: 1.25;
  font-variant-numeric: tabular-nums;
}
.kpi-run { gap: 8px; min-width: 0; }
.kpi-batch { color: var(--sg-muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kpi-empty { color: var(--sg-muted); font-size: 15px; font-weight: 600; }
.kpi-sub { color: var(--sg-muted); font-size: 12px; line-height: 1.45; word-break: break-word; }
.kpi-breakdown { display: flex; flex-wrap: wrap; gap: 2px 7px; }
.kpi-breakdown span { white-space: nowrap; }

.home-grid {
  display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(280px, 1fr);
  gap: 16px; align-items: start;
}
.home-col { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.panel-card :deep(.el-card__header) { padding: 12px 16px; }
.panel-card :deep(.el-card__body) { padding: 13px 14px; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.panel-head b { color: var(--sg-text); font-size: 14px; font-weight: 600; }
.panel-hint { color: var(--sg-muted); font-size: 12px; }
.more-link { color: var(--sg-primary); font-size: 12px; text-decoration: none; white-space: nowrap; }
.more-link:hover { text-decoration: underline; }

.quick-list { display: flex; flex-direction: column; gap: 6px; }
.quick-row {
  display: flex; align-items: center; gap: 11px; padding: 10px 12px;
  border: 1px solid transparent; border-radius: 10px;
  color: var(--sg-text); text-decoration: none;
  transition: background .16s ease, border-color .16s ease;
}
.quick-row:hover { background: var(--sg-bg-soft); border-color: var(--sg-line); }
.quick-icon {
  display: grid; place-items: center; width: 32px; height: 32px; flex: none;
  border-radius: 9px; background: var(--sg-primary-soft); color: var(--sg-primary);
}
.quick-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.quick-text b { color: var(--sg-text); font-size: 13.5px; font-weight: 600; }
.quick-text span { color: var(--sg-muted); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.quick-arrow {
  margin-left: auto; flex: none; color: var(--sg-muted); opacity: .55;
  transition: transform .16s ease, opacity .16s ease, color .16s ease;
}
.quick-row:hover .quick-arrow { opacity: 1; color: var(--sg-primary); transform: translateX(2px); }

.onboarding { display: flex; flex-direction: column; gap: 10px; }
.onboarding-note { margin: 0; color: var(--sg-muted); font-size: 12.5px; }
.onboard-flow { display: flex; align-items: stretch; gap: 8px; flex-wrap: wrap; }
.onboard-step {
  display: flex; align-items: center; gap: 9px; flex: 1 1 160px;
  padding: 10px 12px; border: 1px solid var(--sg-line); border-radius: 10px;
  background: var(--sg-panel-2); color: var(--sg-text); text-decoration: none;
  transition: border-color .16s ease, background .16s ease;
}
.onboard-step:hover { border-color: var(--sg-primary); background: var(--sg-primary-soft); }
.step-num {
  display: grid; place-items: center; width: 22px; height: 22px; flex: none;
  border-radius: 50%; background: var(--sg-primary); color: #fff;
  font-size: 12px; font-weight: 700;
}
.step-text { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.step-text b { font-size: 12.5px; font-weight: 600; }
.step-text span { color: var(--sg-muted); font-size: 11.5px; }
.onboard-arrow { align-self: center; flex: none; color: var(--sg-muted); }

.run-job {
  display: inline-block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  color: var(--sg-text-2); font-weight: 600;
}
.time-text { color: var(--sg-text-2); font-size: 12px; }
.empty-state { padding: 26px 0 20px; text-align: center; color: var(--sg-muted); font-size: 13px; }
.empty-state .inline-link { display: inline-block; margin-top: 8px; }

.recent-list { display: flex; flex-direction: column; gap: 3px; }
.recent-row {
  display: flex; align-items: center; gap: 10px; padding: 8px 9px;
  border-radius: 8px; color: var(--sg-text); text-decoration: none;
  transition: background .15s ease;
}
.recent-row:hover { background: var(--sg-bg-soft); }
.recent-main { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.recent-main b { font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-main span { color: var(--sg-muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-arrow { margin-left: auto; flex: none; color: var(--sg-muted); opacity: .55; }
.recent-row:hover .recent-arrow { color: var(--sg-primary); opacity: 1; }

.side-empty { padding: 8px 2px 4px; }
.side-empty p { margin: 0 0 8px; color: var(--sg-muted); font-size: 12.5px; line-height: 1.6; }
.inline-link { color: var(--sg-primary); font-size: 12.5px; text-decoration: none; }
.inline-link:hover { text-decoration: underline; }

.env-list { display: flex; flex-direction: column; gap: 9px; }
.env-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 13px; }
.env-key { color: var(--sg-muted); }
.env-val { color: var(--sg-text-2); text-align: right; }
.env-status { justify-content: flex-start; gap: 8px; }
.env-status .env-val { color: var(--sg-text); font-weight: 600; }
.status-dot { width: 7px; height: 7px; flex: none; border-radius: 50%; background: var(--sg-accent); box-shadow: 0 0 0 3px var(--sg-accent-soft); }

@media (max-width: 1180px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 1080px) {
  .home-grid { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .kpi-grid { grid-template-columns: 1fr; }
  .onboard-flow { flex-direction: column; }
  .onboard-arrow { display: none; }
}
</style>
