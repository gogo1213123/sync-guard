<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>作业调度</h2>
        <div class="desc">获取层 · ETL 调度工具：按 cron 定时跑同步作业（调度配置存仓库外 scheduler.json）</div>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
          <span>
            <el-button type="primary" :loading="runDueLoading" :disabled="!auth.canOperate" @click="runDue">检查并运行到期任务</el-button>
          </span>
        </el-tooltip>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <el-card shadow="never">
      <template #header><b>同步作业（{{ jobs.length }}）</b></template>
      <el-table v-if="jobs.length" :data="jobs" size="small">
        <el-table-column label="作业" min-width="180">
          <template #default="{ row }"><div class="job-cell"><b>{{ jobLabel(row.name) }}</b><span class="mono">{{ row.name }}</span></div></template>
        </el-table-column>
        <el-table-column label="cron（分 时 日 月 周）" width="220">
          <template #default="{ row }">
            <el-input v-model="row._cron" size="small" placeholder="例：0 2 * * *" :disabled="!auth.canOperate" />
          </template>
        </el-table-column>
        <el-table-column label="下次运行" min-width="170">
          <template #default="{ row }"><span :title="row.schedule?.next_run_at">{{ formatDateTime(row.schedule?.next_run_at) }}</span></template>
        </el-table-column>
        <el-table-column label="最近运行" min-width="170">
          <template #default="{ row }"><span :title="row.schedule?.last_run_at">{{ formatDateTime(row.schedule?.last_run_at) }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.schedule?.last_status" size="small"
                    :type="row.schedule.last_status === 'ok' ? 'success' : 'danger'">{{ scheduleStatusLabel(row.schedule.last_status) }}</el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
              <span>
                <el-button size="small" :disabled="!auth.canOperate" @click="save(row)">保存</el-button>
                <el-button size="small" text :disabled="!auth.canOperate || !row.schedule" @click="clear(row)">清除</el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">当前用户作业目录下没有同步作业。</div>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header><b>调度运行记录</b></template>
      <el-table v-if="runs.length" :data="runs" size="small">
        <el-table-column label="作业" width="190">
          <template #default="{ row }"><div class="job-cell"><b>{{ jobLabel(row.name) }}</b><span class="mono">{{ row.name }}</span></div></template>
        </el-table-column>
        <el-table-column label="开始" min-width="160"><template #default="{ row }"><span :title="row.started_at">{{ formatDateTime(row.started_at) }}</span></template></el-table-column>
        <el-table-column label="结束" min-width="160"><template #default="{ row }"><span :title="row.finished_at">{{ formatDateTime(row.finished_at) }}</span></template></el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ok' ? 'success' : 'danger'">{{ scheduleStatusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="batch_id" label="批次" min-width="190">
          <template #default="{ row }"><span class="mono">{{ row.batch_id }}</span></template>
        </el-table-column>
        <el-table-column prop="message" label="说明" min-width="170" />
      </el-table>
      <div v-else class="empty-tip">
        还没有调度运行记录 —— 设置 cron 后等后台调度跑到，或点「检查并运行到期任务」。
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { formatDateTime, scheduleStatusLabel } from '@/labels'
import { jobLabel } from '@/domainNames'

const auth = useAuth()
const jobs = ref<any[]>([])
const runs = ref<any[]>([])
const loading = ref(false)
const runDueLoading = ref(false)
const warning = ref('')

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/schedules')
    jobs.value = (r.jobs || []).map((j: any) => ({ ...j, _cron: j.schedule?.cron || '' }))
    runs.value = r.runs || []
  } catch (e: any) {
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function save(row: any) {
  if (!row._cron || !row._cron.trim()) {
    ElMessage.warning('先填 cron')
    return
  }
  try {
    const r = await api<any>(`/schedules/${encodeURIComponent(row.name)}`, {
      method: 'POST', json: { cron: row._cron.trim() }
    })
    ElMessage.success(`${row.name}：已设置，下次 ${formatDateTime(r.next_run_at)}`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  }
}

async function clear(row: any) {
  try {
    await api(`/schedules/${encodeURIComponent(row.name)}`, { method: 'DELETE' })
    ElMessage.success(`${row.name}：已清除调度`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  }
}

async function runDue() {
  runDueLoading.value = true
  try {
    const r = await api<any>('/schedules/run-due', { method: 'POST', json: {} })
    const n = (r.ran || []).length
    if (n) ElMessage.success(`本次执行 ${n} 个到期任务`)
    else ElMessage.info('当前没有到期的任务')
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    runDueLoading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.job-cell { display: flex; flex-direction: column; gap: 2px; line-height: 1.35; }
.job-cell b { font-size: 13px; font-weight: 600; }
.job-cell .mono { color: var(--sg-muted); font-size: 11px; }
.toolbar { display: flex; gap: 8px; align-items: center; }
</style>
