<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>作业</h2>
        <div class="desc">新建自己的同步作业：选择源连接/源表、目标连接/目标表、主键与字段，然后预检、初始化或运行。</div>
      </div>
      <el-tooltip :disabled="auth.canOperate" content="只读账号不能新建作业" placement="bottom">
        <span class="head-action">
          <el-button type="primary" :disabled="!auth.canOperate" @click="openCreate">
            <el-icon class="btn-icon"><Plus /></el-icon>新建作业
          </el-button>
        </span>
      </el-tooltip>
    </div>

    <div v-if="loadError" class="load-error">
      <el-alert :title="loadError" type="error" :closable="false" show-icon />
      <el-button size="small" :loading="loading" @click="load">重试</el-button>
    </div>

    <div class="jobs-toolbar">
      <el-input v-model="keyword" class="search-box" clearable placeholder="搜索作业名称、描述、源表或目标表">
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

    <el-card shadow="never" v-loading="loading && !!items.length">
      <el-table v-if="filteredItems.length" :data="filteredItems" size="small">
        <el-table-column label="作业" min-width="220">
          <template #default="{ row }">
            <div class="job-cell">
              <b class="job-name" :title="jobDisplayName(row)">{{ jobDisplayName(row) }}</b>
              <span v-if="row.description" class="job-desc" :title="row.description">{{ row.description }}</span>
              <span v-if="row.id && row.name && row.id !== row.name" class="job-id mono"
                    :title="`物理 ID：${row.id}`">{{ row.id }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="104">
          <template #default="{ row }">
            <el-tag size="small" :type="jobTypeTagType(jobType(row))">{{ jobTypeLabel(jobType(row)) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="源 → 目标" min-width="360">
          <template #default="{ row }">
            <div class="table-cell">
              <div class="table-primary" :title="`${sourceBusinessLabel(row)} → ${targetBusinessLabel(row)}`">
                <span>{{ sourceBusinessLabel(row) }}</span><span class="muted"> → </span><span>{{ targetBusinessLabel(row) }}</span>
              </div>
              <div class="table-sub mono" :title="`${sourcePhysicalLabel(row)} → ${targetPhysicalLabel(row)}`">
                <span>{{ sourcePhysicalLabel(row) }}</span><span class="muted"> → </span><span>{{ targetPhysicalLabel(row) }}</span>
              </div>
              <div v-if="connectionLabel(row)" class="table-conn mono">{{ connectionLabel(row) }}</div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="字段数" width="80" align="right">
          <template #default="{ row }">{{ jobFieldCount(row) }}</template>
        </el-table-column>
        <el-table-column label="写模式" width="96">
          <template #default="{ row }">{{ writeModeLabel(row.write_mode) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="236" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-tooltip :disabled="!execDisabledReason(row)" :content="execDisabledReason(row)" placement="top">
                <span class="action-group">
                  <el-button size="small" :loading="preflighting === jobKey(row)"
                             :disabled="isExecDisabled(row)" @click="preflight(row)">预检</el-button>
                  <el-button size="small" type="primary" :loading="running === jobKey(row)"
                             :disabled="isExecDisabled(row)" @click="runJob(row)">运行</el-button>
                  <el-button size="small" :loading="initializing === jobKey(row)"
                             :disabled="isExecDisabled(row)" title="非破坏性创建缺失的源表、目标表和控制表"
                             @click="initJob(row)">初始化</el-button>
                </span>
              </el-tooltip>
              <el-tooltip :disabled="auth.canOperate" content="只读账号不能删除作业" placement="top">
                <span>
                  <el-button size="small" type="danger" text :loading="deleting === jobKey(row)"
                             :disabled="!auth.canOperate" @click="removeJob(row)">删除</el-button>
                </span>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div v-else-if="items.length" class="empty-tip">
        没有匹配的作业。
        <el-button link type="primary" @click="clearFilters">清除筛选</el-button>
      </div>
      <div v-else-if="loadError" class="empty-tip">作业列表加载失败，请点击上方「重试」。</div>
      <div v-else-if="loading" class="empty-tip">正在加载作业…</div>
      <div v-else class="empty-tip">
        还没有作业。点击右上角「新建作业」，从已有连接创建第一个同步作业。
      </div>
    </el-card>

    <el-dialog v-model="pfVisible" :title="`预检：${pfJob}`" width="560px">
      <el-table v-if="pfChecks.length" :data="pfChecks" size="small" max-height="360">
        <el-table-column prop="level" label="级别" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.level === 'FAIL' ? 'danger' : row.level === 'WARN' ? 'warning' : 'success'">{{ row.level }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="代码" width="90" />
        <el-table-column prop="message" label="说明" />
      </el-table>
      <div v-else class="empty-tip">没有返回预检项。</div>
      <template #footer><el-button @click="pfVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="taskVisible" :title="`任务 #${task?.id || ''}`" width="760px" @closed="stopPoll">
      <div v-if="task" class="task-meta">
        <span>作业：<b>{{ taskJobDisplayName(task.job) }}</b><span v-if="taskJobDisplayName(task.job) !== task.job"
              class="mono muted" :title="task.job">（{{ task.job }}）</span></span>
        <el-tag size="small" :type="taskStatusType(task.status)">{{ taskStatusLabel(task.status) }}</el-tag>
        <span v-if="task.message" class="task-msg">{{ task.message }}</span>
      </div>
      <pre class="task-log">{{ task?.log || '（任务排队中，等待 worker 执行…）' }}</pre>
      <template #footer>
        <el-button @click="taskVisible = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="createVisible" title="新建作业" width="760px" :close-on-click-modal="false"
               :close-on-press-escape="!submitting" :show-close="!submitting" @closed="onCreateDialogClosed">
      <div class="job-form-scroll">
        <el-form label-position="top" class="job-form" @submit.prevent="submitCreate">
          <el-form-item label="作业名称" required>
            <el-input v-model="form.name" maxlength="80" clearable autocomplete="off" placeholder="例如 sync_outpatient_diag" />
            <div class="field-hint">仅支持字母、数字、下划线、连字符和中文，不能包含斜杠。</div>
          </el-form-item>

          <el-form-item label="描述">
            <el-input v-model="form.description" type="textarea" :rows="2" maxlength="200" show-word-limit
                      placeholder="例如 门诊诊断同步（可选）" />
          </el-form-item>

          <div v-if="connectionsError" class="inline-error">
            <el-alert :title="`连接列表加载失败：${connectionsError}`" type="error" :closable="false" show-icon />
            <el-button size="small" :loading="connectionsLoading" @click="loadConnectionOptions">重试</el-button>
          </div>
          <el-alert v-else-if="!connectionsLoading && !connections.length" class="form-alert"
                    title="还没有可用连接，请先到「数据连接」创建连接。" type="warning" :closable="false" show-icon />

          <el-row :gutter="14">
            <el-col :span="12">
              <el-form-item label="源连接" required>
                <el-select v-model="form.sourceConnection" filterable :loading="connectionsLoading"
                           :disabled="connectionsLoading || !connections.length"
                           :placeholder="connectionsLoading ? '正在加载连接…' : '请选择源连接'"
                           style="width: 100%" @change="onSourceConnectionChange">
                  <el-option v-for="c in connections" :key="c.name" :label="c.name" :value="c.name">
                    <div class="option-row">
                      <span class="option-name mono">{{ c.name }}</span>
                      <span class="option-meta">{{ connectionMeta(c) }}</span>
                    </div>
                  </el-option>
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="源表" required>
                <el-select v-model="form.sourceTable" filterable allow-create default-first-option
                           :loading="loadingSourceTables" :disabled="!form.sourceConnection"
                           :placeholder="sourceTablePlaceholder" style="width: 100%"
                           @change="onSourceTableChange">
                  <el-option v-for="t in sourceTables" :key="tableValue(t)" :label="tableValue(t)" :value="tableValue(t)">
                    <div class="option-row">
                      <span class="option-name mono">{{ tableValue(t) }}</span>
                      <span v-if="t.kind" class="option-meta">{{ tableKindLabel(t.kind) }}</span>
                    </div>
                  </el-option>
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>
          <el-alert v-if="sourceTablesError" class="form-alert"
                    :title="`源表清单加载失败：${sourceTablesError}；可直接输入表名，或到「数据连接」检查该连接的主机 / 端口 / 数据库 / 用户名`"
                    type="warning" :closable="false" show-icon />

          <el-row :gutter="14">
            <el-col :span="12">
              <el-form-item label="目标连接" required>
                <el-select v-model="form.targetConnection" filterable :loading="connectionsLoading"
                           :disabled="connectionsLoading || !connections.length"
                           :placeholder="connectionsLoading ? '正在加载连接…' : '请选择目标连接'"
                           style="width: 100%" @change="onTargetConnectionChange">
                  <el-option v-for="c in connections" :key="c.name" :label="c.name" :value="c.name">
                    <div class="option-row">
                      <span class="option-name mono">{{ c.name }}</span>
                      <span class="option-meta">{{ connectionMeta(c) }}</span>
                    </div>
                  </el-option>
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="目标表" required>
                <el-select v-model="form.targetTable" filterable allow-create default-first-option
                           :loading="loadingTargetTables" :disabled="!form.targetConnection"
                           :placeholder="targetTablePlaceholder" style="width: 100%">
                  <el-option v-for="t in targetTables" :key="tableValue(t)" :label="tableValue(t)" :value="tableValue(t)">
                    <div class="option-row">
                      <span class="option-name mono">{{ tableValue(t) }}</span>
                      <span v-if="t.kind" class="option-meta">{{ tableKindLabel(t.kind) }}</span>
                    </div>
                  </el-option>
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>
          <el-alert v-if="targetTablesError" class="form-alert"
                    :title="`目标表清单加载失败：${targetTablesError}；可直接输入表名，或到「数据连接」检查该连接的主机 / 端口 / 数据库 / 用户名`"
                    type="warning" :closable="false" show-icon />

          <el-alert v-if="columnsError" class="form-alert"
                    :title="`源表字段加载失败：${columnsError}；仍可手动输入主键和同步字段，或到「数据连接」检查该连接`"
                    type="warning" :closable="false" show-icon />

          <el-form-item label="主键（按顺序，至少一个）" required>
            <el-select v-model="form.key" multiple filterable allow-create default-first-option
                       :reserve-keyword="false" collapse-tags collapse-tags-tooltip :max-collapse-tags="6"
                       :loading="loadingColumns" placeholder="选择或输入主键字段，顺序即主键顺序"
                       style="width: 100%">
              <el-option v-for="c in columnOptions" :key="c.name" :label="c.name" :value="c.name">
                <div class="option-row">
                  <span class="option-name mono">{{ c.name }}</span>
                  <span class="option-meta">{{ columnMeta(c) }}</span>
                </div>
              </el-option>
            </el-select>
            <div class="field-hint">按主键顺序选择；手动输入后回车添加。主键字段必须同时出现在同步字段中。</div>
          </el-form-item>

          <el-form-item label="同步字段（至少一个）" required>
            <el-select v-model="form.columns" multiple filterable allow-create default-first-option
                       :reserve-keyword="false" collapse-tags collapse-tags-tooltip :max-collapse-tags="8"
                       :loading="loadingColumns" placeholder="选择或输入同步字段" style="width: 100%">
              <el-option v-for="c in columnOptions" :key="c.name" :label="c.name" :value="c.name">
                <div class="option-row">
                  <span class="option-name mono">{{ c.name }}</span>
                  <span class="option-meta">{{ columnMeta(c) }}</span>
                </div>
              </el-option>
            </el-select>
            <div class="field-hint">
              {{ sourceColumns.length ? `已返回 ${sourceColumns.length} 个字段，默认全选，可按需增删或手动输入。` : '可选择源表字段，也可直接输入字段名后回车。' }}
            </div>
            <div v-if="keyOutsideColumns.length" class="field-warning">
              以下主键不在同步字段中：{{ keyOutsideColumns.join('、') }}
            </div>
          </el-form-item>

          <el-row :gutter="14">
            <el-col :span="14">
              <el-form-item label="分片列">
                <el-select v-model="form.shardColumn" filterable allow-create default-first-option clearable
                           :loading="loadingColumns" placeholder="整数列，例如 row_id" style="width: 100%">
                  <el-option v-for="c in shardColumnOptions" :key="c.name" :label="c.name" :value="c.name" />
                </el-select>
                <div class="field-hint">分片列必须是整数列（例如 row_id）：引擎按整数区间切片；主键可以是文本列。</div>
              </el-form-item>
            </el-col>
            <el-col :span="10">
              <el-form-item label="分片大小">
                <el-input-number v-model="form.shardSize" :min="1" :precision="0" :step="1000"
                                 controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item label="写入模式">
            <el-radio-group v-model="form.writeMode">
              <el-radio-button value="upsert">更新写入（upsert）</el-radio-button>
              <el-radio-button value="insert">追加写入（insert）</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <div class="dialog-hint">
            <el-icon><InfoFilled /></el-icon>
            <span>作业配置保存在本地工作区的 jobs 目录，不写入仓库。</span>
          </div>
        </el-form>
      </div>

      <template #footer>
        <el-button :disabled="submitting" @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreate">创建作业</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import { InfoFilled, Plus, Refresh, Search } from '@element-plus/icons-vue'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
import { jobTypeLabel, jobTypeTagType, taskStatusLabel, taskStatusType } from '@/labels'
import { tableLabel } from '@/domainNames'

interface JobItem {
  id?: string
  name?: string
  type?: string
  description?: string
  source_connection?: string
  target_connection?: string
  source_table?: string
  target_table?: string
  write_mode?: string
  field_count?: number | string | null
  columns?: string[]
  [key: string]: any
}

interface ConnectionItem {
  name: string
  dialect?: string
  dsn?: string
  note?: string
  store?: string
}

interface TableItem {
  schema?: string
  name?: string
  kind?: string
  display?: string
}

interface ColumnItem {
  name: string
  type?: string
  nullable?: boolean
  custom?: boolean
}

type WriteMode = 'upsert' | 'insert'

interface CreateJobForm {
  name: string
  description: string
  sourceConnection: string
  sourceTable: string
  targetConnection: string
  targetTable: string
  key: string[]
  columns: string[]
  writeMode: WriteMode
  shardColumn: string
  shardSize: number
}

function emptyCreateForm(): CreateJobForm {
  return {
    name: '',
    description: '',
    sourceConnection: '',
    sourceTable: '',
    targetConnection: '',
    targetTable: '',
    key: [],
    columns: [],
    writeMode: 'upsert',
    shardColumn: '',
    shardSize: 5000
  }
}

const auth = useAuth()

const loading = ref(false)
const loadError = ref('')
const items = ref<JobItem[]>([])
const keyword = ref('')
const activeType = ref('')

const running = ref('')
const preflighting = ref('')
const initializing = ref('')
const deleting = ref('')

const pfVisible = ref(false)
const pfJob = ref('')
const pfChecks = ref<any[]>([])

const taskVisible = ref(false)
const task = ref<any>(null)
let taskTimer: number | undefined
let taskPolling = false
let loadSeq = 0

const createVisible = ref(false)
const submitting = ref(false)
const connections = ref<ConnectionItem[]>([])
const connectionsLoading = ref(false)
const connectionsError = ref('')
const sourceTables = ref<TableItem[]>([])
const targetTables = ref<TableItem[]>([])
const loadingSourceTables = ref(false)
const loadingTargetTables = ref(false)
const sourceTablesError = ref('')
const targetTablesError = ref('')
const sourceColumns = ref<ColumnItem[]>([])
const loadingColumns = ref(false)
const columnsError = ref('')
const form = reactive<CreateJobForm>(emptyCreateForm())

let connectionReq = 0
let sourceTablesReq = 0
let targetTablesReq = 0
let columnsReq = 0

const TYPE_ORDER = ['sync', 'mapping', 'indicator', 'aggregate', 'join']

const typeFilters = computed(() => {
  const counts: Record<string, number> = {}
  for (const job of items.value) {
    const type = jobType(job)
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
    if (activeType.value && jobType(job) !== activeType.value) return false
    if (!q) return true
    const haystack = [
      jobKey(job),
      jobDisplayName(job),
      job.description,
      job.source_connection,
      job.target_connection,
      job.source_table,
      sourceBusinessLabel(job),
      sourcePhysicalLabel(job),
      job.target_table,
      targetBusinessLabel(job),
      targetPhysicalLabel(job),
      jobTypeLabel(jobType(job)),
      writeModeLabel(job.write_mode)
    ]
      .filter((v) => v != null && v !== '' && v !== '—')
      .join(' ')
      .toLowerCase()
    return haystack.includes(q)
  })
})

const columnOptions = computed<ColumnItem[]>(() => {
  const out = sourceColumns.value.slice()
  const seen = new Set(out.map((c) => c.name))
  const extras = [...form.columns, ...form.key, form.shardColumn]
  for (const raw of extras) {
    const name = String(raw || '').trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    out.push({ name, custom: true })
  }
  return out
})

const keyOutsideColumns = computed(() => {
  const cols = new Set(uniqueNames(form.columns))
  return uniqueNames(form.key).filter((name) => !cols.has(name))
})

const shardColumnOptions = computed<ColumnItem[]>(() =>
  columnOptions.value.filter((c) => c.custom || !c.type || isIntColumn(c))
)

const sourceTablePlaceholder = computed(() => {
  if (!form.sourceConnection) return '请先选择源连接'
  if (loadingSourceTables.value) return '正在加载表清单…'
  if (sourceTablesError.value) return '表清单加载失败，可直接输入表名'
  return '选择已有表，或直接输入表名'
})

const targetTablePlaceholder = computed(() => {
  if (!form.targetConnection) return '请先选择目标连接'
  if (loadingTargetTables.value) return '正在加载表清单…'
  if (targetTablesError.value) return '表清单加载失败，可直接输入表名'
  return '选择已有表，或直接输入表名'
})

function jobKey(row: any): string {
  return String(row?.name || row?.id || '').trim()
}

function jobDisplayName(row: any): string {
  return jobKey(row) || '—'
}

function jobType(row: any): string {
  return String(row?.type || 'sync')
}

function taskJobDisplayName(name?: string | null): string {
  const raw = String(name || '').trim()
  if (!raw) return '—'
  const hit = items.value.find((job) => jobKey(job) === raw || String(job?.id || '') === raw)
  return hit ? jobDisplayName(hit) : raw
}

function writeModeLabel(mode?: string | null): string {
  if (!mode) return '—'
  if (mode === 'upsert') return '更新写入'
  if (mode === 'insert') return '追加写入'
  return mode
}

function jobFieldCount(row: any): number | string {
  const n = row?.field_count
  if (n !== null && n !== undefined && n !== '') return n
  if (Array.isArray(row?.columns)) return row.columns.length
  return '—'
}

function isIndicatorNoTarget(row: any): boolean {
  return jobType(row) === 'indicator' && !row?.target_table
}

function sourceBusinessLabel(row: any): string {
  return tableLabel(row?.source_table)
}

function targetBusinessLabel(row: any): string {
  return isIndicatorNoTarget(row) ? '按规则表生成 CRF 表' : tableLabel(row?.target_table)
}

function sourcePhysicalLabel(row: any): string {
  return String(row?.source_table || '').trim() || '—'
}

function targetPhysicalLabel(row: any): string {
  if (isIndicatorNoTarget(row)) return 'crf_*'
  return String(row?.target_table || '').trim() || '—'
}

function connectionLabel(row: any): string {
  const src = String(row?.source_connection || '').trim()
  const tgt = String(row?.target_connection || '').trim()
  if (!src && !tgt) return ''
  return `${src || '—'} → ${tgt || '—'}`
}

function isNonExecutable(row: any): boolean {
  const type = jobType(row)
  return type === 'mapping' || type === 'indicator'
}

function isExecDisabled(row: any): boolean {
  return !auth.canOperate || isNonExecutable(row)
}

function execDisabledReason(row: any): string {
  if (!auth.canOperate) return '只读账号不能执行'
  if (jobType(row) === 'mapping') return '字段映射不是执行型作业，请到「更多功能 → 字段映射」查看'
  if (jobType(row) === 'indicator') return '指标作业请到「更多功能 → 指标开发」操作'
  return ''
}

function clearFilters() {
  keyword.value = ''
  activeType.value = ''
}

function displayDialect(dialect?: string | null): string {
  const raw = String(dialect || '').trim()
  if (!raw) return ''
  if (raw === 'postgres') return 'PostgreSQL'
  if (raw === 'mysql') return 'MySQL'
  return raw
}

function connectionMeta(c: ConnectionItem): string {
  const parts: string[] = []
  if (c.dialect) parts.push(displayDialect(c.dialect))
  if (c.store) parts.push(c.store === 'repo' ? '仓库内' : c.store === 'local' ? '本机' : c.store)
  return parts.join(' · ')
}

function tableValue(table: TableItem | string | null | undefined): string {
  if (typeof table === 'string') return table.trim()
  const display = String(table?.display || '').trim()
  if (display) return display
  const schema = String(table?.schema || '').trim()
  const name = String(table?.name || '').trim()
  return schema && name ? `${schema}.${name}` : name
}

function tableKindLabel(kind?: string | null): string {
  const raw = String(kind || '').trim()
  if (!raw) return ''
  switch (raw.toLowerCase()) {
    case 'table':
    case 'base table':
    case 'r':
      return '表'
    case 'view':
    case 'v':
      return '视图'
    default:
      return raw
  }
}

function isIntColumn(column: ColumnItem): boolean {
  const t = String(column.type || '').toLowerCase()
  return /^(smallint|integer|bigint|int|int2|int4|int8|serial|bigserial|smallserial)$/.test(t)
}

function pickDefaultShard(cols: ColumnItem[]): string {
  if (cols.some((c) => c.name === 'row_id')) return 'row_id'
  const hit = cols.find((c) => isIntColumn(c))
  return hit ? hit.name : ''
}

function columnMeta(column: ColumnItem): string {
  if (column.custom) return '手动输入'
  const parts: string[] = []
  if (column.type) parts.push(column.type)
  if (column.nullable === true) parts.push('可空')
  return parts.join(' · ')
}

function uniqueNames(values: unknown): string[] {
  const list = Array.isArray(values) ? values : [values]
  const out: string[] = []
  const seen = new Set<string>()
  for (const value of list) {
    const name = String(value ?? '').trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    out.push(name)
  }
  return out
}

function normalizeTables(items: unknown): TableItem[] {
  const list: any[] = Array.isArray(items) ? items : []
  const out: TableItem[] = []
  const seen = new Set<string>()
  for (const raw of list) {
    const item: TableItem = typeof raw === 'string'
      ? { display: raw }
      : { schema: raw?.schema, name: raw?.name, kind: raw?.kind, display: raw?.display }
    const value = tableValue(item)
    if (!value || seen.has(value)) continue
    seen.add(value)
    out.push(item)
  }
  return out
}

function normalizeColumns(items: unknown): ColumnItem[] {
  const list: any[] = Array.isArray(items) ? items : []
  const out: ColumnItem[] = []
  const seen = new Set<string>()
  for (const raw of list) {
    const name = String(raw?.name ?? (typeof raw === 'string' ? raw : '')).trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    out.push({
      name,
      type: raw?.type ? String(raw.type) : undefined,
      nullable: raw?.nullable === true
    })
  }
  return out
}

function invalidateCreateRequests() {
  connectionReq++
  sourceTablesReq++
  targetTablesReq++
  columnsReq++
  connectionsLoading.value = false
  loadingSourceTables.value = false
  loadingTargetTables.value = false
  loadingColumns.value = false
}

function resetCreateDialog() {
  invalidateCreateRequests()
  Object.assign(form, emptyCreateForm())
  connections.value = []
  connectionsError.value = ''
  sourceTables.value = []
  targetTables.value = []
  sourceTablesError.value = ''
  targetTablesError.value = ''
  sourceColumns.value = []
  columnsError.value = ''
  submitting.value = false
}

function onCreateDialogClosed() {
  invalidateCreateRequests()
  submitting.value = false
}

function clearSourceColumns() {
  columnsReq++
  loadingColumns.value = false
  columnsError.value = ''
  sourceColumns.value = []
  form.key = []
  form.columns = []
  form.shardColumn = ''
}

async function loadConnectionOptions() {
  const token = ++connectionReq
  connectionsLoading.value = true
  connectionsError.value = ''
  try {
    const r = await api<{ items?: ConnectionItem[] }>('/connections')
    if (token !== connectionReq) return
    connections.value = Array.isArray(r?.items) ? r.items.filter((c) => !!c?.name) : []
  } catch (e: any) {
    if (token !== connectionReq) return
    connections.value = []
    connectionsError.value = e?.message || '数据连接加载失败'
  } finally {
    if (token === connectionReq) connectionsLoading.value = false
  }
}

async function loadTables(connection: string, side: 'source' | 'target') {
  const token = side === 'source' ? ++sourceTablesReq : ++targetTablesReq
  if (side === 'source') {
    sourceTables.value = []
    sourceTablesError.value = ''
    loadingSourceTables.value = true
  } else {
    targetTables.value = []
    targetTablesError.value = ''
    loadingTargetTables.value = true
  }
  try {
    const r = await api<{ items?: TableItem[] }>(`/connections/${encodeURIComponent(connection)}/tables`)
    const list = normalizeTables(r?.items)
    if (side === 'source') {
      if (token !== sourceTablesReq) return
      sourceTables.value = list
    } else {
      if (token !== targetTablesReq) return
      targetTables.value = list
    }
  } catch (e: any) {
    const message = e?.message || '表清单加载失败'
    if (side === 'source') {
      if (token !== sourceTablesReq) return
      sourceTablesError.value = message
    } else {
      if (token !== targetTablesReq) return
      targetTablesError.value = message
    }
  } finally {
    if (side === 'source' && token === sourceTablesReq) loadingSourceTables.value = false
    if (side === 'target' && token === targetTablesReq) loadingTargetTables.value = false
  }
}

async function loadColumns(connection: string, table: string) {
  const token = ++columnsReq
  loadingColumns.value = true
  columnsError.value = ''
  sourceColumns.value = []
  try {
    const r = await api<{ table?: string; columns?: any[] }>(
      `/connections/${encodeURIComponent(connection)}/columns?table=${encodeURIComponent(table)}`
    )
    if (token !== columnsReq) return
    const cols = normalizeColumns(r?.columns)
    sourceColumns.value = cols
    const fetched = cols.map((c) => c.name)
    form.columns = uniqueNames([...fetched, ...form.columns])
    if (!String(form.shardColumn || '').trim()) form.shardColumn = pickDefaultShard(cols)
  } catch (e: any) {
    if (token !== columnsReq) return
    sourceColumns.value = []
    columnsError.value = e?.message || '字段清单加载失败'
  } finally {
    if (token === columnsReq) loadingColumns.value = false
  }
}

function onSourceConnectionChange() {
  sourceTablesReq++
  sourceTables.value = []
  sourceTablesError.value = ''
  loadingSourceTables.value = false
  form.sourceTable = ''
  clearSourceColumns()
  const connection = String(form.sourceConnection || '').trim()
  if (connection) void loadTables(connection, 'source')
}

function onSourceTableChange() {
  clearSourceColumns()
  const connection = String(form.sourceConnection || '').trim()
  const table = String(form.sourceTable || '').trim()
  if (connection && table) void loadColumns(connection, table)
}

function onTargetConnectionChange() {
  targetTablesReq++
  targetTables.value = []
  targetTablesError.value = ''
  loadingTargetTables.value = false
  form.targetTable = ''
  const connection = String(form.targetConnection || '').trim()
  if (connection) void loadTables(connection, 'target')
}

function openCreate() {
  if (!auth.canOperate) return
  resetCreateDialog()
  createVisible.value = true
  void loadConnectionOptions()
}

function validateCreateForm(): string {
  const name = String(form.name || '').trim()
  if (!name) return '请填写作业名称'
  if (!/^[A-Za-z0-9_\u3400-\u9fff-]+$/.test(name)) {
    return '作业名称仅支持字母、数字、下划线、连字符和中文，且不能包含斜杠'
  }
  if (!String(form.sourceConnection || '').trim()) return '请选择源连接'
  if (!String(form.sourceTable || '').trim()) return '请选择或输入源表'
  if (!String(form.targetConnection || '').trim()) return '请选择目标连接'
  if (!String(form.targetTable || '').trim()) return '请选择或输入目标表'
  const key = uniqueNames(form.key)
  if (!key.length) return '请至少选择一个主键字段'
  const columns = uniqueNames(form.columns)
  if (!columns.length) return '请至少选择一个同步字段'
  const missing = key.filter((name) => !columns.includes(name))
  if (missing.length) return `主键字段必须包含在同步字段中：${missing.join('、')}`
  if (!String(form.shardColumn || '').trim()) return '请选择分片列（必须是整数列，例如 row_id）'
  const shardSize = Number(form.shardSize)
  if (!Number.isInteger(shardSize) || shardSize < 1) return '分片大小必须为正整数'
  return ''
}

async function submitCreate() {
  if (submitting.value) return
  const warning = validateCreateForm()
  if (warning) {
    ElMessage.warning(warning)
    return
  }
  const key = uniqueNames(form.key)
  const columns = uniqueNames(form.columns)
  const payload = {
    name: String(form.name || '').trim(),
    description: String(form.description || '').trim(),
    source_connection: String(form.sourceConnection || '').trim(),
    source_table: String(form.sourceTable || '').trim(),
    target_connection: String(form.targetConnection || '').trim(),
    target_table: String(form.targetTable || '').trim(),
    key,
    columns,
    write_mode: form.writeMode,
    shard_column: String(form.shardColumn || '').trim(),
    shard_size: Number(form.shardSize)
  }
  submitting.value = true
  try {
    await api<{ job: any }>('/jobs', { method: 'POST', json: payload })
    ElMessage.success('作业已创建')
    createVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '创建作业失败')
  } finally {
    submitting.value = false
  }
}

function stopPoll() {
  if (taskTimer !== undefined) {
    window.clearInterval(taskTimer)
    taskTimer = undefined
  }
}

async function load() {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  try {
    const r = await api<{ items?: JobItem[] }>('/jobs')
    if (seq !== loadSeq) return
    items.value = Array.isArray(r?.items) ? r.items : []
    if (activeType.value && !typeFilters.value.some((f) => f.type === activeType.value)) {
      activeType.value = ''
    }
  } catch (e: any) {
    if (seq !== loadSeq) return
    // 保留上次成功加载的数据，错误用持久提示，不伪装成“没有作业”
    loadError.value = e?.message || '作业列表加载失败'
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function preflight(row: any) {
  const name = jobKey(row)
  if (!name || isExecDisabled(row) || preflighting.value) return
  preflighting.value = name
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(name)}/preflight`, { method: 'POST', json: {} })
    pfJob.value = name
    pfChecks.value = Array.isArray(r?.checks) ? r.checks : []
    pfVisible.value = true
  } catch (e: any) {
    ElMessage.error(e?.message || '预检失败')
  } finally {
    if (preflighting.value === name) preflighting.value = ''
  }
}

async function runJob(row: any) {
  const name = jobKey(row)
  if (!name || isExecDisabled(row) || running.value) return
  running.value = name
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(name)}/run-async`, { method: 'POST', json: {} })
    if (!r?.task_id) throw new Error('后端未返回任务 ID')
    await openTask(String(r.task_id), name)
  } catch (e: any) {
    ElNotification({ title: '提交失败', type: 'error', message: e?.message || '运行作业失败' })
  } finally {
    if (running.value === name) running.value = ''
  }
}

async function initJob(row: any) {
  const name = jobKey(row)
  if (!name || isExecDisabled(row) || initializing.value) return
  initializing.value = name
  try {
    await api(`/jobs/${encodeURIComponent(name)}/init`, { method: 'POST', json: {} })
    ElMessage.success('表结构已初始化')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '初始化表失败')
  } finally {
    if (initializing.value === name) initializing.value = ''
  }
}

async function removeJob(row: any) {
  const name = jobKey(row)
  if (!name || !auth.canOperate || deleting.value) return
  try {
    await ElMessageBox.confirm(
      `删除作业「${name}」？删除后将从列表中移除，且无法继续预检或运行。`,
      '删除作业',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger'
      }
    )
  } catch {
    return
  }
  deleting.value = name
  try {
    await api(`/jobs/${encodeURIComponent(name)}`, { method: 'DELETE' })
    ElMessage.success('作业已删除')
    if (pfJob.value === name) pfVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '删除作业失败')
  } finally {
    if (deleting.value === name) deleting.value = ''
  }
}

async function openTask(taskId: string, jobName: string) {
  stopPoll()
  task.value = { id: taskId, job: jobName, status: 'queued', message: '', log: '' }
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
    const t = r?.task || {}
    task.value = { ...task.value, ...t }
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
onUnmounted(() => {
  stopPoll()
  invalidateCreateRequests()
})
</script>

<style scoped>
.head-action { display: inline-flex; flex: none; }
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
.job-name { color: var(--sg-text); font-size: 13px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-desc { color: var(--sg-muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-id { color: var(--sg-muted); font-size: 11px; line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.table-cell { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.table-primary { color: var(--sg-text); font-size: 13px; line-height: 1.4; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.table-sub { color: var(--sg-muted); font-size: 11px; line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.table-conn { color: var(--sg-muted); font-size: 11px; line-height: 1.35; opacity: .85; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row-actions { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.action-group { display: inline-flex; align-items: center; gap: 6px; }
.row-actions :deep(.el-button + .el-button) { margin-left: 0; }
.row-actions :deep(.el-button) { padding-left: 9px; padding-right: 9px; }
.empty-tip :deep(.el-button) { margin-left: 2px; }

.job-form-scroll { max-height: calc(100vh - 230px); overflow-y: auto; padding: 2px 4px 0 0; }
.job-form :deep(.el-form-item) { margin-bottom: 14px; }
.job-form :deep(.el-form-item__label) {
  height: auto; padding: 0 0 4px; line-height: 1.4;
  font-size: 12.5px; font-weight: 600; color: var(--sg-text-2);
}
.form-alert { margin: -2px 0 12px; }
.inline-error { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.inline-error :deep(.el-alert) { flex: 1; }
.field-hint { width: 100%; margin-top: 4px; color: var(--sg-muted); font-size: 11.5px; line-height: 1.5; }
.field-warning { width: 100%; margin-top: 3px; color: var(--el-color-danger); font-size: 11.5px; line-height: 1.5; }
.option-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; min-width: 0; }
.option-name { color: inherit; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.option-meta { flex: none; color: var(--sg-muted); font-size: 11px; }
.dialog-hint {
  display: flex; align-items: flex-start; gap: 6px; margin-top: 2px; padding: 9px 11px;
  border: 1px solid var(--sg-line); border-radius: 8px; background: var(--sg-bg-soft);
  color: var(--sg-muted); font-size: 12px; line-height: 1.5;
}
.dialog-hint .el-icon { flex: none; margin-top: 2px; }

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
