<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>作业</h2>
        <div class="desc">配置在 jobs/*.yaml：先预检，再异步执行并查看日志。</div>
      </div>
    </div>

    <div v-if="loadError" class="load-error">
      <el-alert :title="loadError" type="error" :closable="false" show-icon />
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="jobs-toolbar">
      <el-input v-model="keyword" class="search-box" clearable placeholder="搜索作业 ID、描述、源表或目标表">
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>

      <div class="filter-chips" role="group" aria-label="按作业类型筛选">
        <button type="button" class="filter-chip" :class="{ active: activeType === '' }" @click="activeType = ''">
          全部 <span class="chip-count">{{ items.length }}</span>
        </button>
        <button v-for="f in typeFilters" :key="f.type" type="button" class="filter-chip"
                :class="{ active: activeType === f.type }" @click="activeType = f.type">
          {{ f.label }} <span class="chip-count">{{ f.count }}</span>
        </button>
      </div>

      <div class="toolbar-spacer" />
      <div class="toolbar-actions">
        <router-link to="/runs" class="toolbar-link">运行记录</router-link>
        <el-button :loading="loading" @click="load">
          <el-icon class="btn-icon"><Refresh /></el-icon>刷新
        </el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-table v-if="filteredItems.length" :data="filteredItems" size="small">
        <el-table-column label="作业" min-width="240">
          <template #default="{ row }">
            <div class="job-cell">
              <b class="mono job-id" :title="row.id">{{ row.id }}</b>
              <span v-if="row.description" class="job-desc" :title="row.description">{{ row.description }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="104">
          <template #default="{ row }">
            <el-tag size="small" :type="jobTypeTagType(row.type)">{{ jobTypeLabel(row.type) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="源 → 目标" min-width="260">
          <template #default="{ row }">
            <span class="mono">{{ row.source_table || '—' }}</span>
            <span class="muted"> → </span>
            <span v-if="row.type === 'indicator' && !row.target_table" class="muted">按规则表生成 crf_*</span>
            <span v-else class="mono">{{ row.target_table || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="字段数" width="86" align="right">
          <template #default="{ row }">{{ row.field_count != null ? row.field_count : '—' }}</template>
        </el-table-column>
        <el-table-column label="写模式" width="100">
          <template #default="{ row }">{{ writeModeLabel(row.write_mode) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-tooltip :disabled="!actionDisabledReason(row)" :content="actionDisabledReason(row)">
              <span class="row-actions">
                <el-button size="small" :disabled="isActionDisabled(row)" @click="preflight(row)">预检</el-button>
                <el-button size="small" type="primary" :loading="running === row.id"
                           :disabled="isActionDisabled(row)" @click="run(row)">运行</el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>

      <div v-else-if="items.length" class="empty-tip">
        没有匹配的作业。
        <el-button link type="primary" @click="clearFilters">清除筛选</el-button>
      </div>
      <div v-else-if="loadError" class="empty-tip">作业列表加载失败，请点击上方「重试」。</div>
      <div v-else class="empty-tip">
        还没有作业配置。先在 jobs/ 目录添加作业文件，再回来预检和运行。
      </div>
    </el-card>

    <el-dialog v-model="pfVisible" :title="`预检：${pfJob}`" width="560px">
      <el-table :data="pfChecks" size="small" max-height="360">
        <el-table-column prop="level" label="级别" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.level === 'FAIL' ? 'danger' : row.level === 'WARN' ? 'warning' : 'success'">{{ row.level }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="代码" width="90" />
        <el-table-column prop="message" label="说明" />
      </el-table>
      <template #footer><el-button @click="pfVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="taskVisible" :title="`任务 #${task?.id || ''}`" width="760px" @closed="stopPoll">
      <div v-if="task" class="task-meta">
        <span>作业：<b class="mono">{{ task.job }}</b></span>
        <el-tag size="small" :type="taskStatusType(task.status)">{{ taskStatusLabel(task.status) }}</el-tag>
        <span v-if="task.message" class="task-msg">{{ task.message }}</span>
      </div>
      <pre class="task-log">{{ task?.log || '（任务排队中，等待 worker 执行…）' }}</pre>
      <template #footer>
        <el-button @click="taskVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElNotification } from 'element-plus'
import { Refresh, Search } from '@element-plus/icons-vue'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { jobTypeLabel, jobTypeTagType, taskStatusLabel, taskStatusType } from '@/labels'

const auth = useAuth()
const loading = ref(false)
const loadError = ref('')
const items = ref<any[]>([])
const keyword = ref('')
const activeType = ref('')
const running = ref('')
const pfVisible = ref(false)
const pfJob = ref('')
const pfChecks = ref<any[]>([])

const taskVisible = ref(false)
const task = ref<any>(null)
let taskTimer: number | undefined
let taskPolling = false

const TYPE_ORDER = ['sync', 'mapping', 'indicator', 'aggregate', 'join']

const typeFilters = computed(() => {
  const counts: Record<string, number> = {}
  for (const job of items.value) {
    const type = String(job?.type || 'sync')
    counts[type] = (counts[type] || 0) + 1
  }
  const known = TYPE_ORDER.filter((type) => counts[type])
  const unknown = Object.keys(counts).filter((type) => !TYPE_ORDER.includes(type))
  return [...known, ...unknown].map((type) => ({
    type,
    label: jobTypeLabel(type),
    count: counts[type]
  }))
})

const filteredItems = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return items.value.filter((job) => {
    if (activeType.value && String(job?.type || 'sync') !== activeType.value) return false
    if (!q) return true
    const haystack = [job?.id, job?.description, job?.source_table, job?.target_table]
      .filter((v) => v != null && v !== '')
      .join(' ')
      .toLowerCase()
    return haystack.includes(q)
  })
})

function writeModeLabel(mode?: string | null): string {
  if (!mode) return '—'
  if (mode === 'upsert') return '更新写入'
  if (mode === 'append') return '追加写入'
  return mode
}

function isActionDisabled(row: any): boolean {
  return !auth.canOperate || row.type === 'mapping'
}

function actionDisabledReason(row: any): string {
  if (!auth.canOperate) return '只读账号不能执行'
  if (row.type === 'mapping') return '字段映射不是执行型作业，请到「映射」页查看'
  return ''
}

function clearFilters() {
  keyword.value = ''
  activeType.value = ''
}

function stopPoll() {
  if (taskTimer !== undefined) {
    window.clearInterval(taskTimer)
    taskTimer = undefined
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const r = await api<any>('/jobs')
    items.value = r.items || []
    if (activeType.value && !typeFilters.value.some((f) => f.type === activeType.value)) {
      activeType.value = ''
    }
  } catch (e: any) {
    // 保留上次成功加载的数据，错误用持久提示，不伪装成“没有作业”
    loadError.value = e?.message || '作业列表加载失败'
  } finally {
    loading.value = false
  }
}

async function preflight(row: any) {
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(row.id)}/preflight`, { method: 'POST', json: {} })
    pfJob.value = row.id
    pfChecks.value = r.checks || []
    pfVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message)
  }
}

async function run(row: any) {
  running.value = row.id
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(row.id)}/run-async`, { method: 'POST', json: {} })
    await openTask(r.task_id, row.id)
  } catch (e: any) {
    ElNotification({ title: '提交失败', type: 'error', message: e.message })
  } finally {
    running.value = ''
  }
}

async function openTask(taskId: string, jobId: string) {
  stopPoll()
  task.value = { id: taskId, job: jobId, status: 'queued', message: '', log: '' }
  taskVisible.value = true
  await pollTask()
  if (taskVisible.value && task.value && task.value.status !== 'done' && task.value.status !== 'failed') {
    taskTimer = window.setInterval(pollTask, 1500)
  }
}

async function pollTask() {
  if (taskPolling || !task.value) return
  const id = task.value.id
  taskPolling = true
  try {
    const r = await api<any>(`/tasks/${encodeURIComponent(id)}`)
    if (!task.value || task.value.id !== id) return
    const t = r.task
    task.value = t
    if (t.status === 'done' || t.status === 'failed') {
      stopPoll()
      if (t.status === 'done') {
        ElNotification({ title: `任务 ${id} 完成`, type: 'success', message: t.message || '执行完成' })
        await load()
      } else {
        ElNotification({ title: `任务 ${id} 失败`, type: 'error', message: t.message || '执行失败' })
      }
    }
  } catch {
    // 轮询偶发失败不打断，1.5s 后重试
  } finally {
    taskPolling = false
  }
}

onMounted(load)
onUnmounted(stopPoll)
</script>

<style scoped>
.load-error { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.load-error :deep(.el-alert) { flex: 1; }
.jobs-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 12px; }
.search-box { width: 300px; max-width: 100%; }
.filter-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.filter-chip {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 5px 10px; border: 1px solid var(--sg-line); border-radius: 999px;
  background: var(--sg-panel); color: var(--sg-text-2);
  font-family: inherit; font-size: 12px; line-height: 1.4; cursor: pointer;
  transition: border-color .15s ease, color .15s ease, background .15s ease;
}
.filter-chip:hover { border-color: var(--sg-line-strong); color: var(--sg-text); }
.filter-chip.active { border-color: var(--sg-primary); background: var(--sg-primary-soft); color: var(--sg-primary); font-weight: 600; }
.filter-chip:focus-visible { outline: 2px solid var(--sg-primary); outline-offset: 1px; }
.chip-count { font-variant-numeric: tabular-nums; opacity: .75; }
.toolbar-spacer { flex: 1 1 auto; }
.toolbar-actions { display: flex; align-items: center; gap: 10px; }
.toolbar-link { color: var(--sg-primary); font-size: 13px; text-decoration: none; white-space: nowrap; }
.toolbar-link:hover { text-decoration: underline; }
.btn-icon { margin-right: 5px; }

.job-cell { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.job-id { color: var(--sg-text); font-size: 12.5px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-desc { color: var(--sg-muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row-actions { display: inline-flex; align-items: center; }
.row-actions :deep(.el-button + .el-button) { margin-left: 8px; }
.empty-tip :deep(.el-button) { margin-left: 2px; }

.task-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; font-size: 13px; color: var(--sg-text-2); }
.task-msg { color: var(--sg-muted); word-break: break-all; }
.task-log {
  margin: 0; padding: 12px 14px; max-height: 420px; overflow: auto;
  background: var(--sg-bg-soft); border: 1px solid var(--sg-line); border-radius: 8px;
  font-family: ui-monospace, Consolas, monospace; font-size: 12px; line-height: 1.6;
  white-space: pre-wrap; word-break: break-all; color: var(--sg-text-2);
  min-height: 120px;
}
</style>
