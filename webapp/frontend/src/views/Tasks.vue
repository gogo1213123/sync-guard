<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>任务队列</h2>
        <div class="desc">异步作业在后台按顺序执行（同时只跑 1 个），每 1.5 秒自动刷新；点一行或「看日志」查看实时日志</div>
      </div>
      <div>
        <el-button :loading="loading" @click="load(true)">刷新</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-table v-if="items.length" :data="items" size="small" @row-click="openLog">
        <el-table-column label="任务ID" min-width="210">
          <template #default="{ row }"><span class="mono">{{ row.id }}</span></template>
        </el-table-column>
        <el-table-column label="作业" min-width="180">
          <template #default="{ row }"><div class="job-cell"><b>{{ jobLabel(row.job) }}</b><span v-if="jobLabel(row.job) !== row.job" class="mono">{{ row.job }}</span></div></template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="taskStatusType(row.status)">{{ taskStatusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建" min-width="160">
          <template #default="{ row }"><span :title="row.created_at">{{ formatDateTime(row.created_at) }}</span></template>
        </el-table-column>
        <el-table-column label="结束" min-width="160">
          <template #default="{ row }"><span :title="row.finished_at">{{ formatDateTime(row.finished_at) }}</span></template>
        </el-table-column>
        <el-table-column label="耗时" width="100">
          <template #default="{ row }">{{ fmtElapsed(row) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button size="small" @click.stop="openLog(row)">看日志</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">还没有异步任务。到「作业」页点「运行」，任务会出现在这里。</div>
    </el-card>

    <el-dialog v-model="logVisible" :title="`任务 ${logTask?.id || ''}`" width="760px">
      <div v-if="logTask" class="log-meta">
        <span>作业：<b>{{ jobLabel(logTask.job) }}</b><span v-if="jobLabel(logTask.job) !== logTask.job" class="mono muted">（{{ logTask.job }}）</span></span>
        <el-tag size="small" :type="taskStatusType(logTask.status)">{{ taskStatusLabel(logTask.status) }}</el-tag>
        <span v-if="logTask.message" class="log-msg">{{ logTask.message }}</span>
      </div>
      <pre class="log-box">{{ logTask?.log || '（暂无日志，任务排队中…）' }}</pre>
      <template #footer>
        <el-button @click="logVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { jobLabel } from '@/domainNames'
import { formatDateTime, taskStatusLabel, taskStatusType } from '@/labels'

interface TaskRow {
  id: string
  job: string
  status: string
  created_at?: string | null
  started_at?: string | null
  finished_at?: string | null
  message?: string | null
  log?: string | null
}

const items = ref<TaskRow[]>([])
const loading = ref(false)
const logVisible = ref(false)
const logTask = ref<TaskRow | null>(null)

let timer: number | undefined
let inflight = false
let loadedOnce = false

function parseTime(s?: string | null): number | null {
  if (!s) return null
  const t = new Date(s.replace(' ', 'T')).getTime()
  return Number.isNaN(t) ? null : t
}

function fmtElapsed(row: TaskRow): string {
  if (row.status === 'queued') return '—'
  const start = parseTime(row.started_at || row.created_at)
  if (start === null) return '—'
  const end = row.finished_at ? parseTime(row.finished_at) : Date.now()
  if (end === null) return '—'
  const s = Math.max(0, Math.round((end - start) / 1000))
  if (s < 60) return `${s} s`
  return `${Math.floor(s / 60)} 分 ${s % 60} 秒`
}

async function refreshLog() {
  if (!logTask.value) return
  const id = logTask.value.id
  try {
    const r = await api<{ task: TaskRow }>(`/tasks/${encodeURIComponent(id)}`)
    if (logVisible.value && logTask.value && logTask.value.id === id) logTask.value = r.task
  } catch {
    // 轮询期间静默失败，等下一次刷新
  }
}

async function openLog(row: TaskRow) {
  logTask.value = { ...row, log: '' }
  logVisible.value = true
  await refreshLog()
}

async function load(manual = false) {
  if (inflight) return
  inflight = true
  if (manual) loading.value = true
  try {
    const r = await api<{ items: TaskRow[] }>('/tasks?limit=20')
    items.value = r.items || []
    loadedOnce = true
    if (logVisible.value) await refreshLog()
  } catch (e: any) {
    if (manual || !loadedOnce) ElMessage.error(e?.message || '加载任务队列失败')
  } finally {
    inflight = false
    if (manual) loading.value = false
  }
}

onMounted(() => {
  load()
  timer = window.setInterval(() => load(), 1500)
})

onUnmounted(() => {
  if (timer !== undefined) {
    window.clearInterval(timer)
    timer = undefined
  }
})
</script>

<style scoped>
.job-cell { display: flex; flex-direction: column; gap: 2px; line-height: 1.35; }
.job-cell b { font-size: 13px; font-weight: 600; }
.job-cell .mono { color: var(--sg-muted); font-size: 11px; }
:deep(.el-table__row) { cursor: pointer; }
.log-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; font-size: 13px; color: var(--sg-text-2); }
.log-msg { color: var(--sg-muted); word-break: break-all; }
.log-box {
  margin: 0; padding: 12px 14px; max-height: 420px; overflow: auto;
  background: var(--sg-bg-soft); border: 1px solid var(--sg-line); border-radius: 8px;
  font-family: ui-monospace, Consolas, monospace; font-size: 12px; line-height: 1.6;
  white-space: pre-wrap; word-break: break-all; color: var(--sg-text-2);
  min-height: 120px;
}
</style>
