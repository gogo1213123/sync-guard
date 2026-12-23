<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据标准</h2>
        <div class="desc">国标码表 + 字段标准覆盖率 + 码表校验；未核实标准只统计、不判定</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 240px" placeholder="选择作业" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
          <span>
            <el-button :disabled="!auth.canOperate" :loading="seeding" @click="seed">写入码表</el-button>
            <el-button :disabled="!auth.canOperate" :loading="viewing" @click="makeView">建标准视图</el-button>
          </span>
        </el-tooltip>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <div class="grid-cards">
      <el-card shadow="never"><div class="k">码表</div><div class="v">{{ sets.length }}</div><div class="muted">{{ itemCount }} 条码值</div></el-card>
      <el-card shadow="never"><div class="k">字段标准覆盖</div><div class="v">{{ coverage.pct }}%</div><div class="muted">{{ coverage.with_standard }} / {{ coverage.total }} 有标准</div></el-card>
      <el-card shadow="never"><div class="k">码表校验</div><div class="v">{{ report.pass }} / {{ report.warn }} / {{ report.fail }}</div><div class="muted">通过 / 警告 / 未通过</div></el-card>
      <el-card shadow="never"><div class="k">未命中率</div><div class="v">{{ report.unmatched_pct == null ? '—' : report.unmatched_pct + '%' }}</div><div class="muted">{{ report.unmatched_rows }} / {{ report.judged_rows }} 行</div></el-card>
    </div>

    <el-card shadow="never">
      <template #header><b>码表（{{ sets.length }}）</b></template>
      <el-table v-if="sets.length" :data="sets" size="small">
        <el-table-column prop="set_code" label="码表" width="120">
          <template #default="{ row }"><span class="mono">{{ row.set_code }}</span></template>
        </el-table-column>
        <el-table-column prop="set_name" label="名称" min-width="110" />
        <el-table-column prop="standard_no" label="标准号" min-width="150" />
        <el-table-column prop="standard_kind" label="性质" width="120" />
        <el-table-column label="核实" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="String(row.verified || '').includes('待核对') ? 'warning' : 'success'">{{ row.verified }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="items" label="码值数" width="80" />
        <el-table-column label="操作" width="80">
          <template #default="{ row }"><el-button size="small" text @click="showItems(row.set_code)">查看</el-button></template>
        </el-table-column>
      </el-table>
      <div v-else-if="warning" class="empty-tip">数据标准读取失败，请查看上方提示并点击「刷新」重试。</div><div v-else class="empty-tip">码表还没写入目标库 —— 点「写入码表」。</div>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header><b>字段标准校验（{{ table }}）</b></template>
      <el-table :data="report.fields || []" size="small">
        <el-table-column prop="column" label="字段" width="130">
          <template #default="{ row }"><span class="mono">{{ row.column }}</span></template>
        </el-table-column>
        <el-table-column prop="label" label="名称" width="110" />
        <el-table-column prop="standard_no" label="标准号" min-width="150" />
        <el-table-column label="结果" width="80">
          <template #default="{ row }"><el-tag size="small" :type="ltype(row.status)">{{ checkStatusLabel(row.status) }}</el-tag></template>
        </el-table-column>
        <el-table-column label="命中率" width="90">
          <template #default="{ row }">{{ row.rate != null ? row.rate + '%' : '—' }}</template>
        </el-table-column>
        <el-table-column label="未命中样值" min-width="160">
          <template #default="{ row }">{{ (row.samples || []).map((s: any) => s.code + ' × ' + s.n).join('、') || '—' }}</template>
        </el-table-column>
        <el-table-column prop="message" label="说明" min-width="200" />
      </el-table>
    </el-card>

    <el-drawer v-model="itemsVisible" :title="`码表 ${itemsSet}`" size="46%">
      <el-table v-loading="itemsLoading" :data="items" size="small">
        <el-table-column prop="code" label="码值" width="110" />
        <el-table-column prop="name" label="名称" min-width="170" />
        <el-table-column prop="note" label="备注" min-width="160" />
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { checkStatusLabel } from '@/labels'

const auth = useAuth()
const jobs = ref<any[]>([])
const job = ref('')
const table = ref('')
const sets = ref<any[]>([])
const coverage = ref<any>({ total: 0, with_standard: 0, with_code_set: 0, local: 0, pct: 0 })
const report = ref<any>({ fields: [], pass: 0, warn: 0, fail: 0, unmatched_rows: 0, judged_rows: 0, unmatched_pct: null })
const loading = ref(false)
const seeding = ref(false)
const viewing = ref(false)
const warning = ref('')

const itemsVisible = ref(false)
const itemsSet = ref('')
const items = ref<any[]>([])
const itemsLoading = ref(false)

const itemCount = computed(() => sets.value.reduce((n, s) => n + (s.items || 0), 0))

function ltype(s: string) {
  if (s === 'PASS') return 'success'
  if (s === 'WARN') return 'warning'
  if (s === 'FAIL') return 'danger'
  return 'info'
}

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'sync')
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-std-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      const def = jobs.value.find((j: any) => j.id === 'outpatient_diag_pg')
      job.value = hit ? hit.id : (def ? def.id : jobs.value[0].id)
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-std-job', job.value)
  load()
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/standards' + jobQuery())
    table.value = r.table || ''
    sets.value = r.sets || []
    coverage.value = r.coverage || coverage.value
    report.value = r.report || report.value
  } catch (e: any) {
    // 刷新失败时保留上次成功的数据，错误用持久提示承接
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function seed() {
  seeding.value = true
  try {
    const r = await api<any>('/standards/seed' + jobQuery(), { method: 'POST', json: {} })
    ElMessage.success(`已写入码表：${r.seeded} 条码值`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    seeding.value = false
  }
}

async function makeView() {
  viewing.value = true
  try {
    const r = await api<any>('/standards/view' + jobQuery(), { method: 'POST', json: {} })
    if (r.ok) ElMessage.success(`标准视图已创建：${r.view}`)
    else ElMessage.info('当前是 SQLite 后端，不支持 CREATE OR REPLACE VIEW，已跳过')
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    viewing.value = false
  }
}

async function showItems(code: string) {
  itemsSet.value = code
  itemsVisible.value = true
  itemsLoading.value = true
  items.value = []
  try {
    const r = await api<any>(`/standards/${encodeURIComponent(code)}/items` + jobQuery())
    items.value = r.items || []
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    itemsLoading.value = false
  }
}

onMounted(async () => {
  await loadJobs()
  await load()
})
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.k { color: var(--sg-muted); font-size: 12px; }
.v { font-size: 22px; font-weight: 700; margin: 4px 0; }
</style>
