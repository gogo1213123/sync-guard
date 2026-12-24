<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>指标开发</h2>
        <div class="desc">规则表 → 模块 → 三件套（探查 / 提取 / 方案）→ 装载 → 校验（演示数据，自造规则）</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 260px" placeholder="选择指标作业" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <el-card shadow="never">
      <template #header>
        <div class="card-head">
          <span v-if="sheet">规则表 sheet：<b>{{ sheet }}</b></span>
          <span class="hint">{{ items.length }} 个表单</span>
        </div>
      </template>
      <el-table v-if="items.length" :data="items" size="small">
        <el-table-column label="表单" min-width="120">
          <template #default="{ row }"><b>{{ row.form }}</b></template>
        </el-table-column>
        <el-table-column label="目标表" min-width="150">
          <template #default="{ row }"><span class="mono">{{ row.target_table }}</span></template>
        </el-table-column>
        <el-table-column label="字段" width="130">
          <template #default="{ row }">
            {{ row.enabled_count }} 启用<span v-if="row.skipped_count" class="muted"> / {{ row.skipped_count }} 跳过</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="装载行数" width="100">
          <template #default="{ row }">{{ row.loaded_rows != null ? row.loaded_rows : '—' }}</template>
        </el-table-column>
        <el-table-column label="最近校验" width="120">
          <template #default="{ row }">
            <span v-if="row.checks && row.checks.length" :class="passedCount(row.checks) === row.checks.length ? 'ok' : 'bad'">
              {{ passedCount(row.checks) }}/{{ row.checks.length }} PASS
            </span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{ row }">
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
              <span>
                <el-button size="small" :disabled="!auth.canOperate"
                           :loading="busy === row.form + ':scaffold'" @click="act(row, 'scaffold')">生成三件套</el-button>
                <el-button size="small" :disabled="!auth.canOperate"
                           :loading="busy === row.form + ':load'" @click="act(row, 'load')">装载</el-button>
                <el-button size="small" type="primary" :disabled="!auth.canOperate"
                           :loading="busy === row.form + ':verify'" @click="act(row, 'verify')">校验</el-button>
                <el-button size="small" text @click="openDetail(row)">详情</el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">
        没有指标作业。可在用户作业目录（SYNCGUARD_HOME/jobs）中配置 kind: indicator（示例见 examples/jobs/indicator_demo.yaml）。
      </div>
    </el-card>

    <el-drawer v-model="detailVisible" :title="`表单：${detail?.form || ''}`" size="64%">
      <div v-loading="detailLoading" class="detail-body">
        <template v-if="detail">
          <div class="detail-meta">
            <span>目标表 <b class="mono">{{ detail.target_table }}</b></span>
            <span>状态 <el-tag size="small" :type="statusType(detail.status)">{{ statusText(detail.status) }}</el-tag></span>
            <span v-if="detail.loaded_rows != null">装载 {{ detail.loaded_rows }} 行</span>
          </div>

          <div class="sec-head"><b>规则字段（{{ detail.fields.length }}）</b></div>
          <el-table :data="detail.fields" size="small">
            <el-table-column prop="row_no" label="规则行" width="76" />
            <el-table-column prop="code" label="字段编码" width="120">
              <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
            </el-table-column>
            <el-table-column prop="name" label="字段名称" min-width="110" />
            <el-table-column prop="dtype" label="类型" width="80" />
            <el-table-column prop="match_value" label="匹配值" min-width="120" />
            <el-table-column prop="value_col" label="取值列" width="110" />
            <el-table-column label="开发" width="70">
              <template #default="{ row }">
                <el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '是' : '否' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="note" label="备注" min-width="120" />
          </el-table>

          <div class="sec-head"><b>校验结果</b></div>
          <el-table v-if="detail.checks.length" :data="detail.checks" size="small">
            <el-table-column prop="check" label="检查项" min-width="180" />
            <el-table-column label="结果" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'PASS' ? 'success' : 'danger'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="detail" label="说明" min-width="200" />
          </el-table>
          <div v-else class="empty-tip small-tip">还没有校验记录 —— 点上方操作列的「校验」。</div>

          <template v-if="detail.artifacts && detail.artifacts.dir">
            <div class="sec-head"><b>三件套（已生成）</b></div>
            <div class="mono small">{{ detail.artifacts.dir }}</div>
            <div class="mono small">探查：{{ detail.artifacts.probe }}</div>
            <div class="mono small">提取：{{ detail.artifacts.extract }}</div>
            <div class="mono small">方案：{{ detail.artifacts.plan }}</div>
          </template>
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

const auth = useAuth()
const jobs = ref<any[]>([])
const job = ref('')
const sheet = ref('')
const items = ref<any[]>([])
const loading = ref(false)
const warning = ref('')
const busy = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<any>(null)

const STATUS_TEXT: Record<string, string> = {
  todo: '待开始', scaffolded: '已生成', loaded: '已装载', verified: '已校验', failed: '校验未过'
}

function statusText(s: string) { return STATUS_TEXT[s] || s }
function statusType(s: string) {
  if (s === 'verified') return 'success'
  if (s === 'failed') return 'danger'
  if (s === 'loaded') return 'warning'
  if (s === 'scaffolded') return ''
  return 'info'
}
function passedCount(checks: any[]) { return (checks || []).filter((c) => c.status === 'PASS').length }

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'indicator')
    if (!job.value && jobs.value.length) job.value = jobs.value[0].id
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() { load() }

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/indicators' + jobQuery())
    items.value = r.items || []
    sheet.value = r.sheet || ''
  } catch (e: any) {
    items.value = []
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function act(row: any, op: 'scaffold' | 'load' | 'verify') {
  busy.value = `${row.form}:${op}`
  try {
    const r = await api<any>(`/indicators/${encodeURIComponent(row.form)}/${op}` + jobQuery(),
      { method: 'POST', json: {} })
    if (op === 'scaffold') ElMessage.success(`${row.form}：三件套已生成`)
    else if (op === 'load') ElMessage.success(`${row.form}：已装载 ${r.rows} 行`)
    else if (r.passed) ElMessage.success(`${row.form}：校验通过`)
    else ElMessage.warning(`${row.form}：校验未过，点「详情」看哪项没过`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function openDetail(row: any) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await api<any>(`/indicators/${encodeURIComponent(row.form)}` + jobQuery())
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
.card-head { display: flex; align-items: center; gap: 12px; }
.hint { color: var(--sg-muted); font-size: 12px; }
.small { font-size: 12px; }
.ok { color: #3a8d4d; }
.bad { color: #c45656; }
.detail-body { min-height: 200px; }
.detail-meta { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 4px; }
.sec-head { margin: 18px 0 8px; }
.empty-tip.small-tip { padding: 20px 0; font-size: 13px; }
</style>
