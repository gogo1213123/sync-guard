<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>字段映射</h2>
        <div class="desc">映射规格：目标字段 ← 源字段 / 常量 / 拼接，加类型转换与码值映射</div>
      </div>
      <div class="toolbar">
        <el-select v-model="job" style="width: 260px" placeholder="选择映射规格" @change="onJobChange">
          <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <el-card v-if="spec" shadow="never">
      <template #header>
        <div class="card-head">
          <b class="mono">{{ spec.name }}</b>
          <span class="hint">{{ spec.source_table }} → {{ spec.target_table }}</span>
          <span class="hint">主键 {{ spec.key.join(', ') }}</span>
        </div>
      </template>

      <div class="toolbar" style="margin-bottom: 12px">
        <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
          <span>
            <el-button size="small" :disabled="!auth.canOperate" :loading="busy === 'validate'" @click="doValidate">校验</el-button>
            <el-button size="small" :disabled="!auth.canOperate" :loading="busy === 'ddl'" @click="showDdl">查看 DDL</el-button>
            <el-button size="small" :disabled="!auth.canOperate" :loading="busy === 'apply'" @click="applyDdl">执行 DDL</el-button>
            <el-button size="small" type="primary" :disabled="!auth.canOperate" :loading="busy === 'sync'" @click="doSync">同步</el-button>
          </span>
        </el-tooltip>
      </div>

      <el-table :data="spec.fields" size="small">
        <el-table-column prop="target" label="目标字段" width="150">
          <template #default="{ row }"><span class="mono">{{ row.target }}</span></template>
        </el-table-column>
        <el-table-column label="来源" min-width="220">
          <template #default="{ row }">{{ srcText(row) }}</template>
        </el-table-column>
        <el-table-column prop="type" label="类型" width="120" />
        <el-table-column label="码值映射" width="110">
          <template #default="{ row }">
            <el-tag v-if="row.code_map" size="small" type="warning">{{ row.code_map }}</el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="转换" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.cast" size="small" type="info">cast</el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="非空" width="70">
          <template #default="{ row }">{{ row.not_null ? '是' : '' }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <div v-else-if="!warning" class="empty-tip">
      没有映射规格（用户作业目录中带 fields 的配置；示例见 examples/jobs/map_outpatient_diag.yaml）。
    </div>

    <el-dialog v-model="checksVisible" :title="`映射校验：${job}`" width="640px">
      <el-table :data="checks" size="small" max-height="380">
        <el-table-column prop="level" label="级别" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.level === 'FAIL' ? 'danger' : row.level === 'WARN' ? 'warning' : 'success'">{{ row.level }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="代码" width="80" />
        <el-table-column prop="message" label="说明" />
      </el-table>
      <template #footer><el-button @click="checksVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="ddlVisible" :title="`DDL：${spec?.target_table || ''}`" width="780px">
      <pre class="ddl">{{ ddlText }}</pre>
      <template #footer><el-button @click="ddlVisible = false">关闭</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'

const auth = useAuth()
const jobs = ref<any[]>([])
const job = ref('')
const spec = ref<any>(null)
const loading = ref(false)
const warning = ref('')
const busy = ref('')

const checksVisible = ref(false)
const checks = ref<any[]>([])
const ddlVisible = ref(false)
const ddlText = ref('')

function srcText(row: any) {
  if (row.kind === 'source') return 'source: ' + row.source
  if (row.kind === 'const') return 'const: ' + row.const
  if (row.kind === 'concat') return 'concat: ' + (row.concat || []).join(' + ') + (row.sep ? `（${row.sep}）` : '')
  return '—'
}

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

async function loadJobs() {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'mapping')
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-mapping-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      job.value = hit ? hit.id : jobs.value[0].id
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-mapping-job', job.value)
  load()
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    spec.value = await api<any>('/mapping' + jobQuery())
  } catch (e: any) {
    spec.value = null
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function doValidate() {
  busy.value = 'validate'
  try {
    const r = await api<any>('/mapping/validate' + jobQuery(), { method: 'POST', json: {} })
    checks.value = r.checks || []
    checksVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function showDdl() {
  busy.value = 'ddl'
  try {
    const r = await api<any>('/mapping/ddl' + jobQuery(), { method: 'POST', json: {} })
    ddlText.value = (r.stmts || []).map((s: string) => s + ';').join('\n\n')
    ddlVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function applyDdl() {
  try {
    await ElMessageBox.confirm(`在目标库执行 DDL（建表 ${spec.value?.target_table}）？`, '确认', { type: 'warning' })
  } catch { return }
  busy.value = 'apply'
  try {
    const q = jobQuery()
    const url = '/mapping/ddl' + (q ? q + '&apply=1' : '?apply=1')
    const r = await api<any>(url, { method: 'POST', json: {} })
    ElMessage.success(`已执行 ${r.stmts.length} 条 DDL → ${r.target_table}`)
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function doSync() {
  try {
    await ElMessageBox.confirm('按映射执行一次同步（含四层对账）？', '确认', { type: 'warning' })
  } catch { return }
  busy.value = 'sync'
  try {
    const r = await api<any>('/mapping/sync' + jobQuery(), { method: 'POST', json: {} })
    const st = r.stats || {}
    if (r.recon_passed) ElMessage.success(`同步完成：批次 ${st.batch_id}，读 ${st.read} 写 ${st.written}；四层对账 PASS`)
    else ElMessage.warning(`同步完成但四层对账未通过：批次 ${st.batch_id}`)
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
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
.ddl { background: var(--sg-bg); border: 1px solid var(--sg-line); border-radius: 8px; padding: 12px; max-height: 420px; overflow: auto; font-family: ui-monospace, Consolas, monospace; font-size: 12px; white-space: pre-wrap; }
</style>
