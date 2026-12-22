<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>安全管理</h2>
        <div class="desc">数据分级分类（L1 公开 / L2 内部 / L3 敏感 / L4 极敏感）+ 隐私信息保护（脱敏样例）</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 240px" placeholder="选择作业" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <div class="grid-cards">
      <el-card v-for="l in levels" :key="l.code" shadow="never">
        <div class="k">{{ l.code }} · {{ l.name }}</div>
        <div class="v">{{ summary[l.code] || 0 }}</div>
        <div class="muted">{{ l.desc }}</div>
      </el-card>
    </div>

    <el-card shadow="never">
      <template #header>
        <div class="card-head">
          <b>字段分级分类（{{ table }}）</b>
          <span class="hint">共 {{ columns.length }} 列，需脱敏 {{ maskedCount }} 列</span>
        </div>
      </template>
      <el-table v-if="columns.length" :data="columns" size="small">
        <el-table-column prop="column" label="字段" min-width="150">
          <template #default="{ row }"><span class="mono">{{ row.column }}</span></template>
        </el-table-column>
        <el-table-column label="级别" width="130">
          <template #default="{ row }">
            <el-tag size="small" :type="levelType(row.level)">{{ row.level }} {{ row.level_name }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="category" label="类别" width="110" />
        <el-table-column prop="level_desc" label="说明" min-width="220" />
        <el-table-column label="脱敏" width="70">
          <template #default="{ row }">
            <el-tag size="small" :type="row.mask ? 'warning' : 'info'">{{ row.mask ? '是' : '否' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="脱敏样例（原值不展示）" min-width="200">
          <template #default="{ row }">{{ (samples[row.column] || []).join('、') || '—' }}</template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">选一个作业看看字段分级。</div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api'

const jobs = ref<any[]>([])
const job = ref('')
const table = ref('')
const levels = ref<any[]>([])
const columns = ref<any[]>([])
const summary = ref<any>({})
const samples = ref<any>({})
const loading = ref(false)
const warning = ref('')

const maskedCount = computed(() => (columns.value || []).filter((c: any) => c.mask).length)

function levelType(lv: string) {
  if (lv === 'L4') return 'danger'
  if (lv === 'L3') return 'warning'
  if (lv === 'L2') return ''
  return 'info'
}

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'sync')
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-security-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      const def = jobs.value.find((j: any) => j.id === 'outpatient_diag_pg')
      job.value = hit ? hit.id : (def ? def.id : jobs.value[0].id)
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-security-job', job.value)
  load()
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/security' + jobQuery())
    table.value = r.table || ''
    levels.value = r.levels || []
    columns.value = r.columns || []
    summary.value = r.summary || {}
    samples.value = r.samples || {}
  } catch (e: any) {
    columns.value = []
    warning.value = e.message
  } finally {
    loading.value = false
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
.k { color: var(--sg-muted); font-size: 12px; }
.v { font-size: 22px; font-weight: 700; margin: 4px 0; }
</style>
