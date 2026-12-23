<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数仓目录</h2>
        <div class="desc">数仓元数据：表 / 字段 / 注释覆盖 / 结构快照与漂移（仅 PostgreSQL）</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 240px" placeholder="选择作业" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
          <span>
            <el-button type="primary" :disabled="!auth.canOperate || !tables.length" :loading="taking"
                       @click="snapshot">拍快照</el-button>
          </span>
        </el-tooltip>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <div class="grid-cards">
      <el-card shadow="never"><div class="k">表</div><div class="v">{{ tables.length }}</div></el-card>
      <el-card shadow="never"><div class="k">字段</div><div class="v">{{ coverage.total_cols }}</div></el-card>
      <el-card shadow="never"><div class="k">注释覆盖</div><div class="v">{{ coverage.pct }}%</div><div class="muted">{{ coverage.commented }} / {{ coverage.total_cols }} 字段有注释</div></el-card>
      <el-card shadow="never"><div class="k">最近快照</div><div class="v small-v mono" :title="latest?.snap_id">{{ shortSnapId(latest?.snap_id) }}</div><div class="muted">{{ latest ? formatDateTime(latest.taken_at) : '还没拍过快照' }}</div></el-card>
    </div>

    <el-card shadow="never">
      <template #header><b>表（{{ tables.length }}）</b></template>
      <el-table v-if="tables.length" :data="tables" size="small">
        <el-table-column label="表" min-width="220">
          <template #default="{ row }"><span class="mono">{{ row.schema }}.{{ row.table }}</span></template>
        </el-table-column>
        <el-table-column prop="kind" label="类型" width="80" />
        <el-table-column label="行数估算" width="100">
          <template #default="{ row }">{{ row.row_estimate != null ? row.row_estimate : '—' }}</template>
        </el-table-column>
        <el-table-column label="大小" width="90"><template #default="{ row }">{{ row.size }}</template></el-table-column>
        <el-table-column prop="column_count" label="字段" width="70" />
        <el-table-column label="注释覆盖" width="100">
          <template #default="{ row }">
            {{ row.column_count ? Math.round(row.commented_columns / row.column_count * 100) + '%' : '—' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80">
          <template #default="{ row }"><el-button size="small" text @click="openTable(row)">详情</el-button></template>
        </el-table-column>
      </el-table>
      <div v-else-if="warning" class="empty-tip">目录读取失败，请查看上方提示并点击「刷新」重试。</div><div v-else class="empty-tip">没有扫描到表（先确认目标库是 PostgreSQL 且有表）</div>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header><b>结构漂移（最近 {{ drift.length }} 条）</b></template>
      <el-table v-if="drift.length" :data="drift" size="small">
        <el-table-column prop="detected_at" label="发现时间" min-width="170" />
        <el-table-column label="表" min-width="180">
          <template #default="{ row }"><span class="mono">{{ row.schema_name }}.{{ row.table_name }}</span></template>
        </el-table-column>
        <el-table-column prop="change_type" label="变化" width="140" />
        <el-table-column prop="column_name" label="字段" width="140" />
        <el-table-column label="旧值 → 新值" min-width="200">
          <template #default="{ row }">{{ row.old_value || '—' }} → {{ row.new_value || '—' }}</template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">还没有漂移记录 —— 拍两次快照（中间改结构）才会比对出漂移。</div>
    </el-card>

    <el-drawer v-model="detailVisible" :title="`表 ${detail?.table?.schema || ''}.${detail?.table?.table || ''}`" size="66%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="精确行数">{{ detail.row_count }}</el-descriptions-item>
            <el-descriptions-item label="大小">{{ detail.table.size }}</el-descriptions-item>
            <el-descriptions-item label="注释">{{ detail.table.comment || '—' }}</el-descriptions-item>
          </el-descriptions>

          <div class="sec-head"><b>字段（{{ detail.table.columns.length }}）</b></div>
          <el-table :data="detail.table.columns" size="small">
            <el-table-column prop="ordinal" label="#" width="56" />
            <el-table-column prop="name" label="字段" min-width="130">
              <template #default="{ row }"><span class="mono">{{ row.name }}</span></template>
            </el-table-column>
            <el-table-column prop="type" label="类型" min-width="120" />
            <el-table-column prop="nullable" label="可空" width="70" />
            <el-table-column prop="comment" label="注释" min-width="200" />
          </el-table>

          <div class="sec-head"><b>索引（{{ detail.indexes.length }}）</b></div>
          <el-table :data="detail.indexes" size="small">
            <el-table-column prop="indexname" label="索引" width="200" />
            <el-table-column prop="indexdef" label="定义" min-width="300" />
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { formatDateTime } from '@/labels'

const auth = useAuth()
const jobs = ref<any[]>([])
const job = ref('')
const tables = ref<any[]>([])
const drift = ref<any[]>([])
const latest = ref<any>(null)
const coverage = ref<any>({ total_cols: 0, commented: 0, pct: 0 })
const loading = ref(false)
const taking = ref(false)
const warning = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<any>(null)

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

function shortSnapId(id?: string | null): string {
  if (!id) return '—'
  return id.length > 20 ? `${id.slice(0, 11)}…${id.slice(-4)}` : id
}

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'sync')
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-catalog-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      const def = jobs.value.find((j: any) => j.id === 'outpatient_diag_pg')
      job.value = hit ? hit.id : (def ? def.id : jobs.value[0].id)
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-catalog-job', job.value)
  load()
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/catalog' + jobQuery())
    tables.value = r.tables || []
    drift.value = r.drift || []
    latest.value = r.latest || null
    coverage.value = r.coverage || { total_cols: 0, commented: 0, pct: 0 }
  } catch (e: any) {
    // 刷新失败时保留上次成功的数据，错误用持久提示承接
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function snapshot() {
  taking.value = true
  try {
    const r = await api<any>('/catalog/snapshot' + jobQuery(), { method: 'POST', json: {} })
    if (r.first_snapshot) ElMessage.success(`已建立首个快照（${r.tables} 张表）`)
    else if (r.drift === 0) ElMessage.success(`已拍快照（${r.tables} 张表），与上次结构一致`)
    else ElMessage.warning(`已拍快照：发现 ${r.drift} 处结构变化`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    taking.value = false
  }
}

async function openTable(row: any) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await api<any>(
      `/catalog/table?schema=${encodeURIComponent(row.schema)}&table=${encodeURIComponent(row.table)}` + (job.value ? `&job=${encodeURIComponent(job.value)}` : '')
    )
  } catch (e: any) {
    ElMessage.error(e.message)
    detailVisible.value = false
  } finally {
    detailLoading.value = false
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
.small-v { font-size: 13px; word-break: break-all; }
.sec-head { margin: 16px 0 8px; }
</style>
