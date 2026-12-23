<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据质量</h2>
        <div class="desc">质量规则（非空率 / 值域 / 范围 / 唯一）在目标表上的检查结果；跑批成功 ≠ 数据合规</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 240px" placeholder="选择作业" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
          <span>
            <el-button type="primary" :loading="running" :disabled="!auth.canOperate || !rules.length"
                       @click="runCheck">运行检查</el-button>
          </span>
        </el-tooltip>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <el-card shadow="never">
      <template #header>
        <div class="card-head">
          <span>目标表 <b class="mono">{{ table }}</b></span>
          <span class="hint">{{ rules.length }} 条规则</span>
          <span v-if="lastChecked" class="hint">最近检查 {{ formatDateTime(lastChecked) }}</span>
        </div>
      </template>

      <div v-if="!rules.length" class="empty-tip">
        这个作业没有配置质量规则（在 jobs/{{ job }}.yaml 的 quality.rules 里加）
      </div>

      <el-table v-else :data="rows" size="small">
        <el-table-column label="规则" min-width="150">
          <template #default="{ row }"><span class="mono">{{ row.id }}</span></template>
        </el-table-column>
        <el-table-column prop="desc" label="说明" min-width="200" />
        <el-table-column label="类型" width="100">
          <template #default="{ row }"><el-tag size="small" type="info">{{ qualityTypeLabel(row.type) }}</el-tag></template>
        </el-table-column>
        <el-table-column label="级别" width="80">
          <template #default="{ row }"><span :class="{ warn: row.severity === 'warn' }">{{ qualitySeverityLabel(row.severity) }}</span></template>
        </el-table-column>
        <el-table-column label="结果" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.status" size="small" :type="stype(row.status)">{{ checkStatusLabel(row.status) }}</el-tag>
            <span v-else class="muted">未运行</span>
          </template>
        </el-table-column>
        <el-table-column label="检查行数" width="90">
          <template #default="{ row }">{{ row.checked_rows != null ? row.checked_rows : '—' }}</template>
        </el-table-column>
        <el-table-column label="失败行数" width="90">
          <template #default="{ row }">{{ row.failed_rows != null ? row.failed_rows : '—' }}</template>
        </el-table-column>
        <el-table-column label="明细" min-width="240">
          <template #default="{ row }">{{ detailText(row) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header>
        <div class="card-head">
          <b>接口质量校验（源端 {{ iface.table || '—' }}）</b>
          <span class="hint">{{ iface.checked_rows != null ? iface.checked_rows + ' 行' : '' }}</span>
          <el-button size="small" style="margin-left: auto" :loading="ifaceLoading" @click="loadInterface">运行</el-button>
        </div>
      </template>
      <el-alert v-if="ifaceError" :title="ifaceError" type="warning" :closable="false" show-icon />
      <template v-else-if="iface.checks && iface.checks.length">
        <el-table :data="iface.checks" size="small">
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="name" label="检查项" width="200" />
          <el-table-column label="结果" width="80">
            <template #default="{ row }">
              <el-tag size="small" :type="stype(row.status)">{{ checkStatusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="detail" label="说明" min-width="240" />
        </el-table>
        <div v-if="iface.null_rates && iface.null_rates.length" class="hint" style="margin-top: 8px">
          空值率最高：{{ iface.null_rates.slice(0, 3).map((x: any) => x.column + ' ' + x.null_rate + '%').join('、') }}
        </div>
      </template>
      <div v-else class="hint">点「运行」对源表做体检（行数 / 主键非空 / 主键唯一 / 时间列 / 空值率）。</div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { checkStatusLabel, formatDateTime, qualitySeverityLabel, qualityTypeLabel } from '@/labels'

const auth = useAuth()
const jobs = ref<any[]>([])
const job = ref('')
const table = ref('')
const rules = ref<any[]>([])
const results = ref<any[]>([])
const loading = ref(false)
const running = ref(false)
const warning = ref('')

const iface = ref<any>({})
const ifaceError = ref('')
const ifaceLoading = ref(false)

const rows = computed(() => rules.value.map((r: any) => {
  const res = results.value.find((x: any) => x.rule_id === r.id) || {}
  return {
    ...r,
    status: res.status || '',
    checked_rows: res.checked_rows ?? null,
    failed_rows: res.failed_rows ?? null,
    detail: res.detail || {},
    checked_at: res.checked_at || ''
  }
}))
const lastChecked = computed(() => {
  const ts = results.value.map((x: any) => x.checked_at || '').filter(Boolean).sort()
  return ts.length ? ts[ts.length - 1] : ''
})

function stype(s: string) {
  if (s === 'PASS') return 'success'
  if (s === 'WARN') return 'warning'
  if (s === 'FAIL') return 'danger'
  return 'info'
}

function detailText(row: any) {
  const d = row.detail || {}
  if (!row.status) return '—'
  if (row.type === 'not_null') {
    return `空值 ${d.null_rows} 行 · 空值率 ${(Number(d.null_rate) * 100).toFixed(2)}%（上限 ${(Number(d.max_null_rate) * 100).toFixed(0)}%）`
  }
  if (row.type === 'domain') {
    const sm = Array.isArray(d.sample) && d.sample.length ? ` · 样本 ${d.sample.join(', ')}` : ''
    return `允许值 ${(d.allowed || []).join(' / ')} · 失败 ${d.failed_rows} 行${sm}`
  }
  if (row.type === 'range') {
    const sm = Array.isArray(d.sample) && d.sample.length ? ` · 样本 ${d.sample.join(', ')}` : ''
    return `范围 [${d.min ?? '-∞'}, ${d.max ?? '+∞'}] · 失败 ${d.failed_rows} 行${sm}`
  }
  if (row.type === 'unique') {
    return `重复 ${d.duplicate_rows} 行（键 ${(d.columns || []).join(', ')}）`
  }
  return JSON.stringify(d)
}

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'sync')
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-quality-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      const def = jobs.value.find((j: any) => j.id === 'outpatient_diag_pg')
      job.value = hit ? hit.id : (def ? def.id : jobs.value[0].id)
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-quality-job', job.value)
  load()
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/quality' + jobQuery())
    table.value = r.table || ''
    rules.value = r.rules || []
    results.value = r.results || []
  } catch (e: any) {
    rules.value = []
    results.value = []
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function runCheck() {
  running.value = true
  try {
    const r = await api<any>('/quality/run' + jobQuery(), { method: 'POST', json: {} })
    if (r.passed === null || r.passed === undefined) ElMessage.info(r.message || '未配置质量规则')
    else if (r.passed) ElMessage.success(`质量检查通过（通过 ${r.summary.pass} / 警告 ${r.summary.warn} / 未通过 ${r.summary.fail}）`)
    else ElMessage.warning(`质量检查不通过：未通过 ${r.summary.fail} 条`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    running.value = false
  }
}

async function loadInterface() {
  ifaceLoading.value = true
  ifaceError.value = ''
  try {
    iface.value = await api<any>('/quality/interface' + jobQuery())
  } catch (e: any) {
    iface.value = {}
    ifaceError.value = e.message
  } finally {
    ifaceLoading.value = false
  }
}

onMounted(async () => {
  await loadJobs()
  await load()
})
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.card-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.hint { color: var(--sg-muted); font-size: 12px; }
.warn { color: #b88230; }
</style>
