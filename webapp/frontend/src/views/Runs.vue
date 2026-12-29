<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>运行记录</h2>
        <div class="desc">每次运行产生一个批次；点「详情」看分片、四层对账和指标</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 340px" placeholder="选择作业" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="jobOptionLabel(j)" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
        <span v-if="lastLoaded" class="last-loaded">最近刷新 {{ lastLoaded }}</span>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <el-card shadow="never">
      <el-table v-if="items.length" :data="items" size="small">
        <el-table-column label="批次号" min-width="195">
          <template #default="{ row }"><span class="mono">{{ row.batch_id }}</span></template>
        </el-table-column>
        <el-table-column label="作业" min-width="150">
          <template #default="{ row }">
            <div class="job-cell">
              <b class="job-name" :title="row.job">{{ runJobLabel(row.job) }}</b>
              <span v-if="runJobLabel(row.job) !== row.job" class="job-id mono" :title="row.job">{{ row.job }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }"><el-tag size="small" :type="runStatusType(row.status)">{{ runStatusLabel(row.status) }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="rows_written" label="行数" width="82" />
        <el-table-column label="耗时" width="88">
          <template #default="{ row }">{{ row.wall_seconds != null ? row.wall_seconds + ' 秒' : '—' }}</template>
        </el-table-column>
        <el-table-column label="吞吐" width="108">
          <template #default="{ row }">{{ row.rows_per_sec != null ? row.rows_per_sec + ' 行/秒' : '—' }}</template>
        </el-table-column>
        <el-table-column label="分片" width="72">
          <template #default="{ row }">{{ row.shards_committed }}/{{ row.shards }}</template>
        </el-table-column>
        <el-table-column label="开始时间" min-width="155">
          <template #default="{ row }"><span :title="row.started_at">{{ formatDateTime(row.started_at) }}</span></template>
        </el-table-column>
        <el-table-column label="操作" width="76" fixed="right">
          <template #default="{ row }">
            <el-button size="small" @click="openDetail(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">
        这个作业还没有批次记录。到「作业」页运行一次同步，或换一个作业看看。
      </div>
    </el-card>

    <el-drawer v-model="detailVisible" :title="`批次 ${detail?.batch?.batch_id || ''}`" size="72%">
      <div v-loading="detailLoading" class="detail-body">
        <template v-if="detail">
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="作业">
              <b>{{ jobLabel(detail.batch.job) }}</b>
              <span class="mono muted" :title="detail.batch.job">（{{ detail.batch.job }}）</span>
            </el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag size="small" :type="runStatusType(detail.batch.status)">{{ runStatusLabel(detail.batch.status) }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="分片">{{ detail.metrics.shards_committed }} / {{ detail.metrics.shards }}</el-descriptions-item>
            <el-descriptions-item label="写入行数">{{ detail.metrics.rows_written }}</el-descriptions-item>
            <el-descriptions-item label="墙钟耗时">{{ detail.metrics.wall_seconds ?? '—' }} 秒</el-descriptions-item>
            <el-descriptions-item label="吞吐">{{ detail.metrics.rows_per_sec ?? '—' }} 行/秒</el-descriptions-item>
            <el-descriptions-item label="开始时间">{{ formatDateTime(detail.batch.started_at) }}</el-descriptions-item>
            <el-descriptions-item label="结束时间">{{ formatDateTime(detail.batch.finished_at) }}</el-descriptions-item>
            <el-descriptions-item label="最慢分片">
              <template v-if="detail.metrics.slowest_shard">#{{ detail.metrics.slowest_shard.shard_no }} · {{ detail.metrics.slowest_shard.elapsed_ms }} ms</template>
              <template v-else>—</template>
            </el-descriptions-item>
          </el-descriptions>

          <div class="sec-head">
            <b>四层对账</b>
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
              <span>
                <el-button size="small" type="primary" plain :loading="reconciling" :disabled="!auth.canOperate"
                           @click="runReconcile">立即对账</el-button>
              </span>
            </el-tooltip>
          </div>

          <el-table v-if="detail.recon.length" :data="detail.recon" size="small">
            <el-table-column prop="layer" label="层" width="140" />
            <el-table-column label="结果" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="reconStatusType(row.status)">{{ reconStatusLabel(row.status) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="说明">
              <template #default="{ row }">{{ fmtRecon(row) }}</template>
            </el-table-column>
          </el-table>
          <div v-else class="empty-tip small-tip">
            还没有对账记录 —— 点「立即对账」跑四层对账（L1 提交状态 / L2 行数 / L3 主键集合 / L4 内容指纹）
          </div>

          <div class="sec-head"><b>分片（{{ detail.shards.length }}）</b></div>
          <el-table :data="detail.shards" size="small" max-height="320">
            <el-table-column prop="shard_no" label="#" width="60" />
            <el-table-column label="区间" width="130">
              <template #default="{ row }"><span class="mono">{{ row.lo }}–{{ row.hi }}</span></template>
            </el-table-column>
            <el-table-column label="状态" width="130">
              <template #default="{ row }"><el-tag size="small" :type="runStatusType(row.status)">{{ runStatusLabel(row.status) }}</el-tag></template>
            </el-table-column>
            <el-table-column prop="rows_read" label="读" width="80" />
            <el-table-column prop="rows_written" label="写" width="80" />
            <el-table-column label="耗时 ms" width="90">
              <template #default="{ row }">{{ row.elapsed_ms ?? '—' }}</template>
            </el-table-column>
            <el-table-column prop="worker" label="执行进程" width="90" />
            <el-table-column label="错误" min-width="140">
              <template #default="{ row }"><span class="mono err">{{ row.error || '' }}</span></template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { checkStatusLabel, formatDateTime, runStatusLabel, runStatusType } from '@/labels'
import { jobLabel } from '@/domainNames'

const auth = useAuth()
const route = useRoute()
const jobs = ref<any[]>([])
const job = ref('')
const items = ref<any[]>([])
const loading = ref(false)
const warning = ref('')
const lastLoaded = ref('')
let loadSeq = 0

const detailVisible = ref(false)
const detail = ref<any>(null)
const detailLoading = ref(false)
const reconciling = ref(false)

function jobOptionLabel(j: any): string {
  const id = String(j?.id || '')
  const label = jobLabel(id)
  return label && label !== id ? `${label}（${id}）` : id
}

function runJobLabel(id?: string | null): string {
  const label = jobLabel(id)
  if (label !== id) return label
  return jobs.value.some((j: any) => j.id === id) ? String(id || '—') : '历史作业'
}

function reconStatusLabel(s: string): string {
  return checkStatusLabel(s)
}

function reconStatusType(s: string): 'success' | 'danger' {
  return s === 'PASS' ? 'success' : 'danger'
}

function fmtRecon(row: any): string {
  try {
    const d = JSON.parse(row.detail || '{}')
    if (row.layer === 'L1_commit') {
      let s = `批次 ${runStatusLabel(d.batch_status)} · 分片 ${d.shards_committed}/${d.shards_total} 已提交`
      const stuck = d.non_committed || {}
      const keys = Object.keys(stuck).filter((k) => stuck[k])
      if (keys.length) s += ' · 未完成 ' + keys.map((k) => `${runStatusLabel(k)}=${stuck[k]}`).join(' ')
      return s
    }
    if (row.layer === 'L2_rowcount') {
      if (d.reason) return d.reason
      return `源 ${d.source_rows} 行 · 目标 ${d.target_rows} 行 · 差 ${d.diff}（${d.scope}）`
    }
    if (row.layer === 'L3_keyset') {
      return `源键 ${d.source_keys} · 目标键 ${d.target_keys} · 源有目标无 ${d.only_in_source}`
        + ` · 目标有源无 ${d.only_in_target} · 重复键 源 ${d.duplicate_keys_in_source} / 目标 ${d.duplicate_keys_in_target}`
    }
    if (row.layer === 'L4_fingerprint') {
      return `归并 ${d.source_hashes}/${d.target_hashes} 行 · 缺失 ${d.missing_in_target} · 多出 ${d.extra_in_target}`
        + ` · 内容不一致 ${d.content_mismatch} · hash列不一致 ${d.hash_column_mismatch}`
    }
    return row.detail || ''
  } catch {
    return row.detail || ''
  }
}

function jobQuery() {
  return job.value ? `?job=${encodeURIComponent(job.value)}` : ''
}

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = r.items || []
    const fromQuery = String(route.query.job || '')
    if (fromQuery && jobs.value.some((j: any) => j.id === fromQuery)) job.value = fromQuery
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-runs-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      job.value = hit ? hit.id : (jobs.value[0]?.id || '')
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-runs-job', job.value)
  load()
}

function clockText(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

async function load() {
  // 接口一般 <10ms 就回来了，给 loading 一个最短可见时长，刷新按钮才看得出「点过了」
  const seq = ++loadSeq
  const started = performance.now()
  loading.value = true
  warning.value = ''
  let ok = false
  try {
    const r = await api<any>('/runs' + jobQuery())
    if (seq !== loadSeq) return
    items.value = r.items || []
    warning.value = r.warning || ''
    ok = !warning.value
  } catch (e: any) {
    if (seq !== loadSeq) return
    items.value = []
    warning.value = e.message
  }
  if (seq !== loadSeq) return
  const rest = 450 - (performance.now() - started)
  if (rest > 0) await new Promise((resolve) => setTimeout(resolve, rest))
  if (seq !== loadSeq) return
  loading.value = false
  if (ok) lastLoaded.value = clockText(new Date())
}

async function openDetail(row: any) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await api<any>(`/runs/${encodeURIComponent(row.batch_id)}` + jobQuery())
  } catch (e: any) {
    ElMessage.error(e.message)
    detailVisible.value = false
  } finally {
    detailLoading.value = false
  }
}

async function runReconcile() {
  if (!detail.value) return
  reconciling.value = true
  try {
    const bid = detail.value.batch.batch_id
    const r = await api<any>(`/runs/${encodeURIComponent(bid)}/reconcile` + jobQuery(), { method: 'POST', json: {} })
    ElMessage.success(r.passed ? '四层对账通过' : '对账未通过，请看下方明细')
    await openDetail({ batch_id: bid })
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    reconciling.value = false
  }
}

onMounted(async () => {
  await loadJobs()
  await load()
})
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.last-loaded { color: var(--sg-muted); font-size: 12px; white-space: nowrap; }
.detail-body { min-height: 200px; }
.sec-head { display: flex; align-items: center; justify-content: space-between; margin: 18px 0 8px; }
.empty-tip.small-tip { padding: 20px 0; font-size: 13px; }
.err { color: #c45656; }
.job-cell { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.job-name { color: var(--sg-text); font-size: 13px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-id { color: var(--sg-muted); font-size: 11px; line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
