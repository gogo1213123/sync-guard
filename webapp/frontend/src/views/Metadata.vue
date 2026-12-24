<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>元数据管理</h2>
        <div class="desc">血缘关系分析 / 指标算法分析 / 数据存储周期分析</div>
      </div>
      <el-button :loading="loading" @click="reload">刷新</el-button>
    </div>

    <el-tabs v-model="tab" @tab-change="onTab">
      <el-tab-pane label="血缘关系分析" name="lineage">
        <el-alert v-if="lineageWarning" :title="lineageWarning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />
        <div class="grid-cards">
          <el-card shadow="never"><div class="k">表（节点）</div><div class="v">{{ lineage.nodes.length }}</div></el-card>
          <el-card shadow="never"><div class="k">血缘关系（边）</div><div class="v">{{ lineage.edges.length }}</div></el-card>
        </div>
        <el-card shadow="never">
          <template #header><b>表级血缘（源表 → 目标表）</b></template>
          <el-table v-if="lineage.edges.length" :data="lineage.edges" size="small">
            <el-table-column label="来源表" min-width="210">
              <template #default="{ row }"><TableRef :name="row.from" /></template>
            </el-table-column>
            <el-table-column width="40"><template #default>→</template></el-table-column>
            <el-table-column label="目标表" min-width="210">
              <template #default="{ row }"><TableRef :name="row.to" /></template>
            </el-table-column>
            <el-table-column label="类型" width="110">
              <template #default="{ row }"><el-tag size="small" :type="kindType(row.kind)">{{ jobTypeLabel(row.kind) }}</el-tag></template>
            </el-table-column>
            <el-table-column label="作业 / 表单" min-width="220">
              <template #default="{ row }">
                <div class="job-ref">
                  <b>{{ jobLabel(row.name) }}</b>
                  <span class="mono muted" :title="row.name">{{ row.name }}<template v-if="row.label"> · {{ row.label }}</template></span>
                </div>
              </template>
            </el-table-column>
          </el-table>
          <div v-else class="empty-tip">jobs/ 下还没有能推导出血缘的作业配置。</div>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="指标算法分析" name="algo">
        <el-card shadow="never">
          <template #header>
            <div class="card-head">
              <b>指标算法（来自规则表）</b>
              <span class="hint">{{ algo.items.length }} 个字段（启用 {{ algoEnabled }} 个）</span>
            </div>
          </template>
          <el-table v-if="algo.items.length" :data="algo.items" size="small">
            <el-table-column prop="form" label="表单" width="100" />
            <el-table-column prop="code" label="字段编码" width="120">
              <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
            </el-table-column>
            <el-table-column prop="name" label="名称" width="110" />
            <el-table-column prop="dtype" label="类型" width="80" />
            <el-table-column label="算法：匹配条件" min-width="220">
              <template #default="{ row }"><span class="mono">{{ row.match_field }} = '{{ row.match_value }}'</span></template>
            </el-table-column>
            <el-table-column label="取值列" width="100">
              <template #default="{ row }"><span class="mono">{{ row.value_col }}</span></template>
            </el-table-column>
            <el-table-column label="目标表" min-width="140">
              <template #default="{ row }"><span class="mono">{{ row.target_table }}</span></template>
            </el-table-column>
            <el-table-column prop="row_no" label="规则行" width="70" />
            <el-table-column label="开发" width="70">
              <template #default="{ row }">
                <el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '是' : '否' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
          <div v-else class="empty-tip">没有指标作业（kind: indicator 的配置）。</div>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="数据存储周期分析" name="storage">
        <div class="toolbar" style="margin-bottom: 12px">
          <el-select v-model="job" style="width: 240px" placeholder="选择作业" @change="onJobChange">
            <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
          </el-select>
          <span class="hint">基于「数据表」快照（仅 PostgreSQL）</span>
        </div>
        <el-alert v-if="storageWarning" :title="storageWarning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />
        <div class="grid-cards">
          <el-card shadow="never"><div class="k">快照数</div><div class="v">{{ storage.snapshot_count }}</div><div class="muted">{{ storage.latest_at || '—' }}</div></el-card>
          <el-card shadow="never"><div class="k">表数</div><div class="v">{{ storage.tables ? storage.tables.length : 0 }}</div></el-card>
          <el-card shadow="never"><div class="k">总大小</div><div class="v">{{ storage.total_size || '—' }}</div></el-card>
          <el-card shadow="never"><div class="k">总行数估算</div><div class="v">{{ storage.total_rows != null ? storage.total_rows : '—' }}</div></el-card>
        </div>
        <el-card shadow="never">
          <template #header><b>存储用量 / 增长（按大小排序）</b></template>
          <el-table v-if="storage.tables && storage.tables.length" :data="storage.tables" size="small">
            <el-table-column label="表" min-width="220">
              <template #default="{ row }"><span class="mono">{{ row.table }}</span></template>
            </el-table-column>
            <el-table-column label="行数估算" width="110">
              <template #default="{ row }">{{ row.rows }}</template>
            </el-table-column>
            <el-table-column label="大小" width="100">
              <template #default="{ row }">{{ row.size }}</template>
            </el-table-column>
            <el-table-column label="占比" width="80">
              <template #default="{ row }">{{ row.pct }}%</template>
            </el-table-column>
            <el-table-column label="较上快照 Δ行" width="120">
              <template #default="{ row }">{{ row.growth_rows != null ? (row.growth_rows >= 0 ? '+' : '') + row.growth_rows : '—' }}</template>
            </el-table-column>
            <el-table-column label="较上快照 Δ大小" width="130">
              <template #default="{ row }">{{ row.growth_size || '—' }}</template>
            </el-table-column>
          </el-table>
          <div v-else class="empty-tip">还没有快照数据 —— 先到「数据表」点「拍快照」。</div>
        </el-card>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, onMounted, ref } from 'vue'
import { api } from '@/api'
import { jobTypeLabel } from '@/labels'
import { jobLabel, tableLabel, tableSub } from '@/domainNames'

const tab = ref('lineage')
const loading = ref(false)

const lineage = ref<any>({ nodes: [], edges: [] })
const lineageWarning = ref('')
const algo = ref<any>({ jobs: [], items: [] })
const algoEnabled = computed(() => (algo.value.items || []).filter((x: any) => x.enabled).length)

const jobs = ref<any[]>([])
const job = ref('')
const storage = ref<any>({ snapshot_count: 0, tables: [] })
const storageWarning = ref('')
let storageLoaded = false

const TableRef = defineComponent({
  name: 'TableRef',
  props: { name: { type: String, default: '' } },
  setup(props) {
    return () => {
      const physical = tableSub(props.name)
      return h('div', { class: 'table-ref' }, [
        h('b', { class: 'table-ref-name' }, tableLabel(props.name)),
        physical ? h('span', { class: 'table-ref-sub mono muted', title: physical }, physical) : null
      ])
    }
  }
})

function kindType(k: string) {
  if (k === 'sync') return 'success'
  if (k === 'mapping') return 'warning'
  if (k === 'indicator') return ''
  return 'info'
}

async function loadLineage() {
  lineageWarning.value = ''
  try {
    lineage.value = await api<any>('/metadata/lineage')
  } catch (e: any) {
    lineageWarning.value = e.message
  }
}

async function loadAlgo() {
  try {
    algo.value = await api<any>('/metadata/algorithms')
  } catch (e: any) {
    algo.value = { jobs: [], items: [] }
  }
}

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'sync')
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-meta-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      const def = jobs.value.find((j: any) => j.id === 'outpatient_diag_pg')
      job.value = hit ? hit.id : (def ? def.id : jobs.value[0].id)
    }
  } catch { /* ignore */ }
}

async function loadStorage() {
  if (!job.value) return
  storageLoaded = true
  storageWarning.value = ''
  try {
    storage.value = await api<any>('/metadata/storage?job=' + encodeURIComponent(job.value))
  } catch (e: any) {
    storage.value = { snapshot_count: 0, tables: [] }
    storageWarning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-meta-job', job.value)
  loadStorage()
}

function onTab(name: string | number) {
  if (name === 'storage' && !storageLoaded) loadStorage()
}

async function reload() {
  loading.value = true
  try {
    await Promise.all([loadLineage(), loadAlgo()])
    if (job.value) await loadStorage()
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadLineage(), loadAlgo(), loadJobs()])
})
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.card-head { display: flex; align-items: center; gap: 12px; }
.k { color: var(--sg-muted); font-size: 12px; }
.v { font-size: 22px; font-weight: 700; margin: 4px 0; }
.hint { color: var(--sg-muted); font-size: 12px; }
.job-ref { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.job-ref b { color: var(--sg-text); font-size: 13px; font-weight: 600; }
.job-ref span { font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.table-ref { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.table-ref :deep(.table-ref-name) { color: var(--sg-text); font-size: 13px; }
.table-ref :deep(.table-ref-sub) { font-size: 11px; line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
