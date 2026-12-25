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
        <span v-if="lastRefreshedAt" class="refresh-stamp" :title="`最近一次成功刷新：${lastRefreshedAt}`">最近刷新 {{ lastRefreshedAt }}</span>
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
        <el-table-column label="源 → 目标" min-width="320">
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
        <el-table-column label="操作" width="292" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-tooltip :disabled="!editDisabledReason(row)" :content="editDisabledReason(row)" placement="top">
                <span>
                  <el-button size="small" :loading="editingLoading === jobKey(row)"
                             :disabled="isEditDisabled(row)" @click="openEdit(row)">编辑</el-button>
                </span>
              </el-tooltip>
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

    <el-dialog v-model="jobDialogVisible" :title="dialogTitle" :width="dialogWidth + 'px'" top="6vh" class="job-dialog" draggable
               :close-on-click-modal="false" :close-on-press-escape="!submitting" :show-close="!submitting"
               @closed="onJobDialogClosed">
      <div ref="formScrollRef" class="job-form-scroll"
           :style="dialogBodyHeight ? { maxHeight: dialogBodyHeight + 'px', height: dialogBodyHeight + 'px' } : {}">
        <el-form label-position="top" class="job-form" @submit.prevent="submitJob">
          <el-form-item label="作业名称" required>
            <el-input v-model="form.name" maxlength="80" clearable autocomplete="off" :disabled="isEditMode"
                      placeholder="例如 sync_outpatient_diag" />
            <div class="field-hint">
              {{ isEditMode ? '作业名称创建后不可修改' : '仅支持字母、数字、下划线、连字符和中文，不能包含斜杠。' }}
            </div>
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
                           :placeholder="targetTablePlaceholder" style="width: 100%" @change="onTargetTableChange">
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
                       :loading="loadingColumns || targetKeyLoading" placeholder="选择或输入主键字段，顺序即主键顺序"
                       style="width: 100%" @change="onKeyChange">
              <el-option v-for="c in columnOptions" :key="c.name" :label="c.name" :value="c.name">
                <div class="option-row">
                  <span class="option-name mono">{{ c.name }}</span>
                  <span class="option-meta">{{ columnMeta(c) }}</span>
                </div>
              </el-option>
            </el-select>
            <div class="field-hint">按主键顺序选择；手动输入后回车添加。主键字段必须同时出现在同步字段中。</div>
            <div v-if="keyHint" class="key-hint" :class="keyHint.tone">{{ keyHint.text }}</div>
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
      <div class="dialog-resize-handle" title="拖动调整窗口大小；双击恢复默认大小"
           @mousedown.prevent="startResize" @dblclick="resetDialogSize"></div>

      <template #footer>
        <el-button :disabled="submitting" @click="jobDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitJob">{{ isEditMode ? '保存修改' : '创建作业' }}</el-button>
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

interface ColumnsResponse {
  table?: string
  columns?: any[]
  primary_key?: string[]
  unique_keys?: string[][]
}

interface JobDetail {
  name?: string
  description?: string
  type?: string
  source_connection?: string
  source_table?: string
  target_connection?: string
  target_table?: string
  key?: string[]
  columns?: string[]
  shard_column?: string
  shard_size?: number
  write_mode?: string
}

type WriteMode = 'upsert' | 'insert'

type KeyDetectionKind = 'source-pk' | 'source-unique' | 'target'

interface KeyDetection {
  kind: KeyDetectionKind
  columns: string[]
}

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
const lastRefreshedAt = ref('')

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

const jobDialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const editingName = ref('')
const editingLoading = ref('')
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
const autoKey = ref<KeyDetection | null>(null)
const keyManual = ref(false)
const sourceKeyDetection = ref<KeyDetection | null>(null)
const targetKeyDetection = ref<KeyDetection | null>(null)
const keyDetectionTried = ref(false)
const targetKeyLoading = ref(false)

// 对话框尺寸：新建/编辑共用；关闭对话框不重置，组件存活期间记住用户上次拖拽的大小
const DEFAULT_DIALOG_WIDTH = 760
const MAX_DIALOG_WIDTH = 1280
const MIN_DIALOG_WIDTH = 560
const DIALOG_WIDTH_VIEWPORT_GAP = 40
const MIN_DIALOG_BODY_HEIGHT = 240
const DIALOG_HEIGHT_VIEWPORT_GAP = 200
const DEFAULT_BODY_MAX_HEIGHT_GAP = 290
const dialogWidth = ref(DEFAULT_DIALOG_WIDTH)
// 0 表示未手动拖过高度：沿用 CSS 默认 max-height: calc(100vh - 230px)
const dialogBodyHeight = ref(0)
const formScrollRef = ref<HTMLElement | null>(null)

// 最近一次成功创建/保存的连接组合（非响应式）：仅用于下次「新建」的默认连接
const LAST_CONN_STORAGE_KEY = 'sg-jobs-last-conn'
let pendingConnDefaults = false

let connectionReq = 0
let sourceTablesReq = 0
let targetTablesReq = 0
let columnsReq = 0
let targetKeyReq = 0
let editDetailReq = 0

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

const isEditMode = computed(() => dialogMode.value === 'edit')

const dialogTitle = computed(() => (isEditMode.value ? '编辑作业' : '新建作业'))

const keyHint = computed<{ text: string; tone: 'auto' | 'miss' } | null>(() => {
  const current = uniqueNames(form.key)
  const auto = autoKey.value
  if (auto && current.length && isKeyAutoOwned()) {
    const names = current.join('、')
    if (auto.kind === 'target') return { text: `已按目标表唯一索引识别主键：${names}（可修改）`, tone: 'auto' }
    if (auto.kind === 'source-pk') return { text: `已按源表主键识别主键：${names}（可修改）`, tone: 'auto' }
    return { text: `已按源表唯一索引识别主键：${names}（可修改）`, tone: 'auto' }
  }
  if (!current.length && !sourceKeyDetection.value && !targetKeyDetection.value && keyDetectionTried.value) {
    return { text: '未在表里识别到主键/唯一键，请手动选择', tone: 'miss' }
  }
  return null
})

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

function isEditableJob(row: any): boolean {
  return jobType(row) === 'sync'
}

function isEditDisabled(row: any): boolean {
  return !auth.canOperate || !isEditableJob(row)
}

function editDisabledReason(row: any): string {
  if (!auth.canOperate) return '只读账号不能编辑作业'
  if (!isEditableJob(row)) {
    const type = jobType(row)
    if (type === 'mapping') return '字段映射不支持在此编辑，请到「更多功能 → 字段映射」查看'
    if (type === 'indicator') return '指标作业不支持在此编辑，请到「更多功能 → 指标开发」操作'
    return `${jobTypeLabel(type)}类型作业不是可编辑的同步作业`
  }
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

function sameNameList(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false
  }
  return true
}

function autoKeyColumns(): string[] {
  return autoKey.value ? uniqueNames(autoKey.value.columns) : []
}

// 当前主键是否仍是「自动识别填进去、用户没手动改过」的状态（空主键视为可被识别结果填充）
function isKeyAutoOwned(): boolean {
  if (keyManual.value) return false
  const current = uniqueNames(form.key)
  if (!current.length) return true
  const auto = autoKeyColumns()
  return auto.length > 0 && sameNameList(current, auto)
}

function onKeyChange() {
  const current = uniqueNames(form.key)
  if (!current.length) {
    // 清空主键不算「手动改过自动值」：允许后续表字段识别重新填入
    keyManual.value = false
    return
  }
  keyManual.value = !sameNameList(current, autoKeyColumns())
}

function detectKeyColumns(r: ColumnsResponse | null | undefined): { from: 'pk' | 'unique'; columns: string[] } | null {
  const pk = uniqueNames(r?.primary_key)
  if (pk.length) return { from: 'pk', columns: pk }
  const uniques = Array.isArray(r?.unique_keys) ? r.unique_keys : []
  for (const raw of uniques) {
    const cols = uniqueNames(raw)
    if (cols.length) return { from: 'unique', columns: cols }
  }
  return null
}

function applyKeyDetection(detection: KeyDetection | null | undefined) {
  if (!detection) return
  const cols = uniqueNames(detection.columns)
  if (!cols.length) return
  // 用户手动改过主键（或编辑态回填的主键）时不自动覆盖
  if (!isKeyAutoOwned()) return
  autoKey.value = { kind: detection.kind, columns: cols }
  keyManual.value = false
  form.key = cols.slice()
  // 识别出的主键必须同时在同步字段里：顺手补齐缺失列，避免一识别就报 keyOutsideColumns
  const current = uniqueNames(form.columns)
  const missing = cols.filter((name) => !current.includes(name))
  if (missing.length) form.columns = [...current, ...missing]
}

function resetKeyDetection() {
  autoKey.value = null
  keyManual.value = false
  sourceKeyDetection.value = null
  targetKeyDetection.value = null
  keyDetectionTried.value = false
}

// 目标表被清空/切换时：如果当前主键还是目标表自动识别的结果，回退到源表识别结果
function revertTargetAutoKey() {
  if (!autoKey.value || autoKey.value.kind !== 'target' || keyManual.value) return
  const fallback = sourceKeyDetection.value
  if (fallback) {
    applyKeyDetection(fallback)
    return
  }
  autoKey.value = null
  keyManual.value = false
  form.key = []
}

function invalidateCreateRequests() {
  connectionReq++
  sourceTablesReq++
  targetTablesReq++
  columnsReq++
  targetKeyReq++
  connectionsLoading.value = false
  loadingSourceTables.value = false
  loadingTargetTables.value = false
  loadingColumns.value = false
  targetKeyLoading.value = false
}

function resetCreateDialog() {
  invalidateCreateRequests()
  resetKeyDetection()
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
  dialogMode.value = 'create'
  editingName.value = ''
  pendingConnDefaults = false
}

function onJobDialogClosed() {
  // 关闭动画期间如果已经重新打开（例如快速切到新建/编辑），不要清掉新表单
  if (jobDialogVisible.value) return
  resetCreateDialog()
}

// ---------- 对话框缩放（右下角手柄；标题栏拖动用 el-dialog 原生 draggable） ----------

function maxDialogWidthPx(): number {
  const viewport = typeof window === 'undefined' ? 0 : window.innerWidth
  if (!viewport) return MAX_DIALOG_WIDTH
  return Math.min(MAX_DIALOG_WIDTH, viewport - DIALOG_WIDTH_VIEWPORT_GAP)
}

function clampDialogWidth(value: number): number {
  const raw = Number.isFinite(value) ? value : DEFAULT_DIALOG_WIDTH
  const upper = Math.max(MIN_DIALOG_WIDTH, maxDialogWidthPx())
  return Math.round(Math.min(Math.max(raw, MIN_DIALOG_WIDTH), upper))
}

function maxDialogBodyHeightPx(): number {
  const viewport = typeof window === 'undefined' ? 0 : window.innerHeight
  if (!viewport) return MIN_DIALOG_BODY_HEIGHT
  return Math.max(MIN_DIALOG_BODY_HEIGHT, viewport - DIALOG_HEIGHT_VIEWPORT_GAP)
}

function clampDialogBodyHeight(value: number): number {
  const raw = Number.isFinite(value) && value > 0 ? value : MIN_DIALOG_BODY_HEIGHT
  return Math.round(Math.min(Math.max(raw, MIN_DIALOG_BODY_HEIGHT), maxDialogBodyHeightPx()))
}

// 把尺寸夹回范围：宽 560 ~ min(1280, 视口宽-40)；高 240 ~ 视口高-160（仅当高度已被固定为 px）
function clampDialogSize() {
  dialogWidth.value = clampDialogWidth(dialogWidth.value)
  if (dialogBodyHeight.value > 0) dialogBodyHeight.value = clampDialogBodyHeight(dialogBodyHeight.value)
}

function resetDialogSize() {
  dialogWidth.value = DEFAULT_DIALOG_WIDTH
  dialogBodyHeight.value = 0
}

let dialogResizing = false
let resizeStartX = 0
let resizeStartY = 0
let resizeStartWidth = 0
let resizeStartHeight = 0

// 拖拽起点高度：已固定为 px 就直接用；仍是自适应高度时量一下当前渲染高度，避免一拖就跳
function currentDialogBodyHeightPx(): number {
  if (dialogBodyHeight.value > 0) return dialogBodyHeight.value
  const el = formScrollRef.value
  const measured = el ? el.getBoundingClientRect().height : 0
  if (measured > 0) return Math.round(measured)
  const viewport = typeof window === 'undefined' ? 0 : window.innerHeight
  return clampDialogBodyHeight(viewport - DEFAULT_BODY_MAX_HEIGHT_GAP)
}

function onDialogResizeMove(ev: MouseEvent) {
  if (!dialogResizing) return
  dialogWidth.value = clampDialogWidth(resizeStartWidth + (ev.clientX - resizeStartX))
  const nextHeight = clampDialogBodyHeight(resizeStartHeight + (ev.clientY - resizeStartY))
  // 只有确实拖了高度（或本来就已是 px 高度）才切换成固定高度；只拖宽度时保持默认自适应高度
  if (dialogBodyHeight.value > 0 || nextHeight !== resizeStartHeight) {
    dialogBodyHeight.value = nextHeight
  }
}

function onDialogResizeEnd() {
  stopDialogResize()
}

function stopDialogResize() {
  dialogResizing = false
  window.removeEventListener('mousemove', onDialogResizeMove)
  window.removeEventListener('mouseup', onDialogResizeEnd)
}

function startResize(e: MouseEvent) {
  if (e.button !== 0) return
  clampDialogSize()
  dialogResizing = true
  resizeStartX = e.clientX
  resizeStartY = e.clientY
  resizeStartWidth = dialogWidth.value
  resizeStartHeight = currentDialogBodyHeightPx()
  window.addEventListener('mousemove', onDialogResizeMove)
  window.addEventListener('mouseup', onDialogResizeEnd)
}

function clearSourceColumns() {
  columnsReq++
  loadingColumns.value = false
  columnsError.value = ''
  sourceColumns.value = []
  form.key = []
  form.columns = []
  form.shardColumn = ''
  autoKey.value = null
  keyManual.value = false
  sourceKeyDetection.value = null
  keyDetectionTried.value = false
}

async function loadConnectionOptions() {
  const token = ++connectionReq
  connectionsLoading.value = true
  connectionsError.value = ''
  try {
    const r = await api<{ items?: ConnectionItem[] }>('/connections')
    if (token !== connectionReq) return
    connections.value = Array.isArray(r?.items) ? r.items.filter((c) => !!c?.name) : []
    // 新建态拿到连接列表后再应用默认连接（保证在 loadConnectionOptions 之后，不用固定 setTimeout）
    if (pendingConnDefaults && jobDialogVisible.value && !isEditMode.value) {
      pendingConnDefaults = false
      applyDefaultConnections()
    }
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

async function loadColumns(connection: string, table: string, options: { keepSelection?: boolean } = {}) {
  const token = ++columnsReq
  const keepSelection = options.keepSelection === true
  loadingColumns.value = true
  columnsError.value = ''
  sourceColumns.value = []
  if (!keepSelection) keyDetectionTried.value = false
  try {
    const r = await api<ColumnsResponse>(
      `/connections/${encodeURIComponent(connection)}/columns?table=${encodeURIComponent(table)}`
    )
    if (token !== columnsReq) return
    const cols = normalizeColumns(r?.columns)
    sourceColumns.value = cols
    if (!keepSelection) {
      const fetched = cols.map((c) => c.name)
      form.columns = uniqueNames([...fetched, ...form.columns])
      if (!String(form.shardColumn || '').trim()) form.shardColumn = pickDefaultShard(cols)
    }
    const hit = detectKeyColumns(r)
    sourceKeyDetection.value = hit
      ? { kind: hit.from === 'pk' ? 'source-pk' : 'source-unique', columns: hit.columns }
      : null
    keyDetectionTried.value = true
    // 源表识别只在尚未拿到目标表识别结果时生效（目标端唯一索引优先）
    if (sourceKeyDetection.value && !(autoKey.value?.kind === 'target' && !keyManual.value)) {
      applyKeyDetection(sourceKeyDetection.value)
    }
    // 目标表已选：用最近一次目标表识别结果兜底（目标优先）
    if (form.targetConnection && form.targetTable) applyKeyDetection(targetKeyDetection.value)
  } catch (e: any) {
    if (token !== columnsReq) return
    sourceColumns.value = []
    columnsError.value = e?.message || '字段清单加载失败'
  } finally {
    if (token === columnsReq) loadingColumns.value = false
  }
}

async function loadTargetKey(connection: string, table: string) {
  const token = ++targetKeyReq
  targetKeyLoading.value = true
  targetKeyDetection.value = null
  try {
    const r = await api<ColumnsResponse>(
      `/connections/${encodeURIComponent(connection)}/columns?table=${encodeURIComponent(table)}`
    )
    if (token !== targetKeyReq) return
    keyDetectionTried.value = true
    const hit = detectKeyColumns(r)
    targetKeyDetection.value = hit ? { kind: 'target', columns: hit.columns } : null
    applyKeyDetection(targetKeyDetection.value)
  } catch {
    // 目标表主键识别是辅助能力：失败时保留源表识别结果，提交时由后端校验兜底
    if (token !== targetKeyReq) return
    targetKeyDetection.value = null
  } finally {
    if (token === targetKeyReq) targetKeyLoading.value = false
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
  targetKeyReq++
  targetTables.value = []
  targetTablesError.value = ''
  loadingTargetTables.value = false
  targetKeyLoading.value = false
  targetKeyDetection.value = null
  form.targetTable = ''
  revertTargetAutoKey()
  const connection = String(form.targetConnection || '').trim()
  if (connection) void loadTables(connection, 'target')
}

function onTargetTableChange() {
  targetKeyReq++
  targetKeyLoading.value = false
  targetKeyDetection.value = null
  revertTargetAutoKey()
  const connection = String(form.targetConnection || '').trim()
  const table = String(form.targetTable || '').trim()
  if (connection && table) void loadTargetKey(connection, table)
}

// ---------- 新建作业默认值：作业名称 + 默认连接 ----------

function pad2(value: number): string {
  return String(value).padStart(2, '0')
}

function buildDefaultJobName(date: Date): string {
  const stamp = String(date.getFullYear()) + pad2(date.getMonth() + 1) + pad2(date.getDate())
  const clock = pad2(date.getHours()) + pad2(date.getMinutes())
  return 'sync_' + stamp + '_' + clock
}

function takenJobNames(): Set<string> {
  const taken = new Set<string>()
  for (const job of items.value) {
    const id = String(job?.id ?? '').trim()
    const name = String(job?.name ?? '').trim()
    if (id) taken.add(id)
    if (name) taken.add(name)
  }
  return taken
}

function nextAvailableJobName(base: string): string {
  const taken = takenJobNames()
  if (!taken.has(base)) return base
  let seq = 2
  while (taken.has(base + '_' + seq)) seq += 1
  return base + '_' + seq
}

function applyDefaultJobName() {
  if (isEditMode.value) return
  if (String(form.name || '').trim()) return
  form.name = nextAvailableJobName(buildDefaultJobName(new Date()))
}

function readLastConn(): { source: string; target: string } | null {
  try {
    const raw = window.localStorage.getItem(LAST_CONN_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    const source = String(parsed?.source ?? '').trim()
    const target = String(parsed?.target ?? '').trim()
    if (!source || !target) return null
    return { source, target }
  } catch {
    return null
  }
}

function writeLastConn(source: string, target: string) {
  const src = String(source ?? '').trim()
  const tgt = String(target ?? '').trim()
  if (!src && !tgt) return
  try {
    window.localStorage.setItem(LAST_CONN_STORAGE_KEY, JSON.stringify({ source: src, target: tgt }))
  } catch {
    // localStorage 被禁用 / 配额满时忽略：只影响下次「新建」的默认连接
  }
}

function matchConnectionByKeywords(list: ConnectionItem[], keywords: string[]): string {
  for (const conn of list) {
    const lower = conn.name.toLowerCase()
    if (keywords.some((keyword) => lower.includes(keyword))) return conn.name
  }
  return ''
}

function fallbackConnectionName(list: ConnectionItem[], preferredIndex: number, avoid: string): string {
  const preferred = list[preferredIndex]?.name || ''
  if (preferred && preferred !== avoid) return preferred
  const other = list.find((conn) => conn.name !== avoid)
  return other?.name || preferred || list[0]?.name || ''
}

function resolveDefaultConnections(list: ConnectionItem[]): { source: string; target: string } | null {
  const names = new Set(list.map((conn) => conn.name))
  const last = readLastConn()
  if (last && names.has(last.source) && names.has(last.target)) return last

  let source = matchConnectionByKeywords(list, ['src', 'source'])
  let target = matchConnectionByKeywords(list, ['dst', 'dest', 'target'])
  if (list.length === 1) {
    const only = list[0].name
    source = source || only
    target = target || only
  } else if (list.length >= 2) {
    if (!source) source = fallbackConnectionName(list, 0, '')
    if (!target) target = fallbackConnectionName(list, 1, source)
  } else {
    return null
  }
  if (!source && !target) return null
  return { source: source || target, target: target || source }
}

function applyDefaultConnections() {
  if (isEditMode.value) return
  const list = connections.value.filter((conn) => !!conn?.name)
  if (!list.length) return
  const resolved = resolveDefaultConnections(list)
  if (!resolved) return
  if (!String(form.sourceConnection || '').trim() && resolved.source) {
    form.sourceConnection = resolved.source
    // 与用户手动选择走同一路径：重置源表/字段并预载表清单，但不自动选表
    onSourceConnectionChange()
  }
  if (!String(form.targetConnection || '').trim() && resolved.target) {
    form.targetConnection = resolved.target
    onTargetConnectionChange()
  }
}

function openCreate() {
  if (!auth.canOperate) return
  editDetailReq++
  editingLoading.value = ''
  resetCreateDialog()
  applyDefaultJobName()
  pendingConnDefaults = true
  jobDialogVisible.value = true
  void loadConnectionOptions()
}

async function openEdit(row: any) {
  if (!auth.canOperate || isEditDisabled(row) || editingLoading.value) return
  const name = jobKey(row)
  if (!name) return
  const token = ++editDetailReq
  editingLoading.value = name
  try {
    const r = await api<{ job?: JobDetail }>(`/jobs/${encodeURIComponent(name)}`)
    if (token !== editDetailReq) return
    const job = r?.job
    if (!job || typeof job !== 'object') throw new Error('后端未返回作业详情')
    resetCreateDialog()
    dialogMode.value = 'edit'
    editingName.value = name
    applyJobDetail(job)
    jobDialogVisible.value = true
    void loadConnectionOptions()
    if (form.sourceConnection) void loadTables(form.sourceConnection, 'source')
    if (form.targetConnection) void loadTables(form.targetConnection, 'target')
    if (form.sourceConnection && form.sourceTable) {
      // 编辑态预载源表字段：保留详情回填的 key / columns / shardColumn，不默认全选
      void loadColumns(form.sourceConnection, form.sourceTable, { keepSelection: true })
    }
    if (form.targetConnection && form.targetTable) {
      void loadTargetKey(form.targetConnection, form.targetTable)
    }
  } catch (e: any) {
    if (token === editDetailReq) ElMessage.error(e?.message || '加载作业详情失败')
  } finally {
    if (editingLoading.value === name) editingLoading.value = ''
  }
}

function applyJobDetail(job: JobDetail) {
  form.name = String(job.name || editingName.value || '').trim()
  form.description = String(job.description || '')
  form.sourceConnection = String(job.source_connection || '').trim()
  form.sourceTable = String(job.source_table || '').trim()
  form.targetConnection = String(job.target_connection || '').trim()
  form.targetTable = String(job.target_table || '').trim()
  form.key = uniqueNames(job.key)
  form.columns = uniqueNames(job.columns)
  form.writeMode = job.write_mode === 'insert' ? 'insert' : 'upsert'
  form.shardColumn = String(job.shard_column || '').trim()
  const size = Number(job.shard_size)
  form.shardSize = Number.isFinite(size) && size >= 1 ? Math.round(size) : 5000
}

function validateJobForm(): string {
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

function buildJobPayload() {
  return {
    name: String(form.name || '').trim(),
    description: String(form.description || '').trim(),
    source_connection: String(form.sourceConnection || '').trim(),
    source_table: String(form.sourceTable || '').trim(),
    target_connection: String(form.targetConnection || '').trim(),
    target_table: String(form.targetTable || '').trim(),
    key: uniqueNames(form.key),
    columns: uniqueNames(form.columns),
    write_mode: form.writeMode,
    shard_column: String(form.shardColumn || '').trim(),
    shard_size: Number(form.shardSize)
  }
}

async function submitJob() {
  if (submitting.value) return
  const warning = validateJobForm()
  if (warning) {
    ElMessage.warning(warning)
    return
  }
  const payload = buildJobPayload()
  const editing = isEditMode.value
  const name = editing ? editingName.value || payload.name : payload.name
  submitting.value = true
  try {
    if (editing) {
      await api<{ job: any }>(`/jobs/${encodeURIComponent(name)}`, { method: 'PUT', json: payload })
      ElMessage.success('作业已保存')
    } else {
      await api<{ job: any }>('/jobs', { method: 'POST', json: payload })
      ElMessage.success('作业已创建')
    }
    writeLastConn(form.sourceConnection, form.targetConnection)
    jobDialogVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || (editing ? '保存作业失败' : '创建作业失败'))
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

const MIN_LOADING_MS = 450

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms)
  })
}

function formatClock(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

async function load() {
  const seq = ++loadSeq
  const startedAt = performance.now()
  loading.value = true
  loadError.value = ''
  try {
    const r = await api<{ items?: JobItem[] }>('/jobs')
    if (seq !== loadSeq) return
    items.value = Array.isArray(r?.items) ? r.items : []
    if (activeType.value && !typeFilters.value.some((f) => f.type === activeType.value)) {
      activeType.value = ''
    }
    lastRefreshedAt.value = formatClock(new Date())
  } catch (e: any) {
    if (seq !== loadSeq) return
    // 保留上次成功加载的数据，错误用持久提示，不伪装成“没有作业”
    loadError.value = e?.message || '作业列表加载失败'
  } finally {
    if (seq === loadSeq) {
      // 请求再快也让 loading 至少持续一小段时间，避免「点一下没反应」
      const remain = MIN_LOADING_MS - (performance.now() - startedAt)
      if (remain > 0) await sleep(remain)
      // sleep 期间可能又发起了新的 load：过期请求不能关掉新请求的 loading
      if (seq === loadSeq) loading.value = false
    }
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

onMounted(() => {
  void load()
  window.addEventListener('resize', clampDialogSize)
})
onUnmounted(() => {
  stopPoll()
  stopDialogResize()
  window.removeEventListener('resize', clampDialogSize)
  editDetailReq++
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
.refresh-stamp { color: var(--sg-muted); font-size: 11.5px; line-height: 1.4; white-space: nowrap; font-variant-numeric: tabular-nums; }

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

.job-form-scroll { max-height: calc(100vh - 290px); overflow-y: auto; padding: 2px 4px 0 0; }
/* 缩放手柄相对 .el-dialog 绝对定位；Element Plus 2.x 的 .el-dialog 自带 position: relative，这里补一道保险 */
:deep(.el-dialog.job-dialog) { position: relative; }
.dialog-resize-handle {
  position: absolute; right: 2px; bottom: 2px; width: 18px; height: 18px;
  cursor: nwse-resize; user-select: none; z-index: 2; opacity: .55;
  background:
    linear-gradient(135deg,
      transparent 0, transparent 46%, var(--sg-muted) 46%, var(--sg-muted) 56%, transparent 56%,
      transparent 66%, var(--sg-muted) 66%, var(--sg-muted) 76%, transparent 76%,
      transparent 86%, var(--sg-muted) 86%, var(--sg-muted) 94%, transparent 94%);
  transition: opacity .15s ease;
}
.dialog-resize-handle:hover { opacity: 1; }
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
.key-hint { width: 100%; margin-top: 3px; color: var(--el-color-warning); font-size: 11.5px; line-height: 1.5; }
.key-hint.auto { color: var(--sg-primary); }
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
