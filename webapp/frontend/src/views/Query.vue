<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据查询</h2>
        <div class="desc">登录一个数据库连接后，选表、勾字段就能看数据；只读，不会改库</div>
      </div>
    </div>

    <!-- 未连接：只显示登录入口 -->
    <el-card v-if="!session" shadow="never">
      <div class="login-tip">
        <p class="big">还没有登录数据库</p>
        <p class="hint">选择一个连接并登录，才能查看表清单和数据。密码只在内存里，不落盘。</p>
        <el-button type="primary" @click="openLogin">登录数据库</el-button>
      </div>
    </el-card>

    <template v-else>
      <!-- 已连接状态条：不显示密码框 -->
      <el-card shadow="never" class="conn-bar">
        <div class="conn-info">
          <span class="type-chip" :class="session.dialect"><i class="dot" />{{ displayType(session.dialect) }}</span>
          <b>{{ session.name }}</b>
          <span v-if="session.host" class="hint mono">{{ session.host }}:{{ session.port }}</span>
          <span v-if="session.database" class="hint mono">{{ session.database }}</span>
        </div>
        <div class="conn-actions">
          <el-button size="small" :loading="loadingTables" @click="loadTables">刷新表</el-button>
          <el-button size="small" @click="openLogin">切换连接</el-button>
          <el-button size="small" type="danger" plain @click="disconnect">断开</el-button>
        </div>
      </el-card>

      <el-card shadow="never" class="builder">
        <el-form label-width="64px" @submit.prevent>
          <el-form-item label="表名">
            <div class="row">
              <el-select v-model="table" filterable allow-create default-first-option
                         :placeholder="tables.length ? '选择表，或直接输入表名' : '直接输入表名（点「刷新表」可拉取清单）'"
                         style="width: 420px" @change="onTableChange">
                <el-option v-for="t in tables" :key="t.display" :label="tableOptionLabel(t)" :value="t.display">
                  <span :title="t.display">{{ tableOptionLabel(t) }}</span>
                  <span class="kind">{{ t.kind }}</span>
                </el-option>
              </el-select>
              <span v-if="columns.length" class="hint">{{ columns.length }} 个字段</span>
            </div>
          </el-form-item>

          <el-form-item label="字段">
            <div class="fields">
              <template v-if="columns.length">
                <div class="fields-bar">
                  <el-input v-model="fieldQuery" placeholder="搜索字段名 / 类型" clearable size="small" class="field-search" />
                  <el-button link type="primary" size="small" @click="checkVisible">全选</el-button>
                  <el-button link size="small" @click="clearFields">清空</el-button>
                  <el-button link size="small" @click="invertVisible">反选</el-button>
                  <el-checkbox v-model="onlySelected" size="small">只看已选</el-checkbox>
                  <span class="hint">已选 <b>{{ checked.length }}</b> / {{ columns.length }}</span>
                  <span v-if="filtering" class="hint">· 当前显示 {{ visibleColumns.length }} 个</span>
                </div>
                <div class="field-box">
                  <el-checkbox-group v-model="checked" class="field-grid">
                    <el-checkbox v-for="c in visibleColumns" :key="c.name" :value="c.name" :title="`${c.name} · ${c.type}`">
                      <span class="cname">{{ c.name }}</span>
                    </el-checkbox>
                  </el-checkbox-group>
                  <div v-if="!visibleColumns.length" class="hint no-hit">没有匹配的字段</div>
                </div>
                <div v-if="columns.length > AUTO_SELECT_MAX && !checked.length" class="hint warn">
                  字段较多（{{ columns.length }} 个），默认不勾选：点「全选」或先搜索再勾。
                </div>
              </template>
              <span v-else class="hint">选好表名后会自动带出字段；也可以不选，默认查全部字段</span>
            </div>
          </el-form-item>

          <el-form-item label="条件">
            <div class="conds">
              <div v-for="(f, i) in filters" :key="i" class="cond-row">
                <el-select v-model="f.field" filterable placeholder="字段" size="small" style="width: 200px">
                  <el-option v-for="c in columns" :key="c.name" :label="c.name" :value="c.name" />
                </el-select>
                <el-select v-model="f.op" size="small" style="width: 110px">
                  <el-option v-for="o in OPS" :key="o.value" :label="o.label" :value="o.value" />
                </el-select>
                <el-input v-model="f.value" size="small" style="width: 220px"
                          :disabled="f.op === 'is_null' || f.op === 'not_null'"
                          :placeholder="f.op === 'contains' ? '包含的文字' : '值'"
                          @keyup.enter="runQuery" />
                <el-button size="small" text type="danger" @click="removeFilter(i)">删除</el-button>
              </div>
              <div class="cond-actions">
                <el-button size="small" :disabled="!columns.length" @click="addFilter">+ 添加条件</el-button>
                <span v-if="!filters.length" class="hint">不加条件 = 查全表（最多 {{ limit }} 行）</span>
              </div>
            </div>
          </el-form-item>

          <el-form-item label="行数">
            <div class="row">
              <el-input-number v-model="limit" :min="1" :max="1000" :step="100"
                               controls-position="right" style="width: 140px" />
              <el-button type="primary" :loading="running" :disabled="!table"
                         @click="runQuery">查询</el-button>
              <span class="hint">最多 1000 行</span>
            </div>
          </el-form-item>
        </el-form>
      </el-card>

      <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"
                style="margin: 14px 0" />

      <el-card v-if="result" shadow="never" style="margin-top: 14px">
        <template #header>
          <div class="res-head">
            <b class="mono">{{ result.table }}</b>
            <span class="hint">
              返回 {{ result.row_count }} 行<span v-if="result.truncated">（还有更多，已截断）</span>
              · {{ result.elapsed_ms }} ms
            </span>
          </div>
        </template>
        <el-table :data="result.rows" size="small" border stripe max-height="560">
          <el-table-column type="index" label="#" width="56" />
          <el-table-column v-for="(c, i) in result.columns" :key="c + i" :label="c" min-width="150">
            <template #default="{ row }">
              <span v-if="row[i] === null" class="null">NULL</span>
              <span v-else class="mono">{{ row[i] }}</span>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <div v-else-if="!error" class="empty-tip">
        还没有查询结果。选表、勾字段，然后点「查询」。
      </div>
    </template>

    <!-- 登录数据库 -->
    <el-dialog v-model="loginVisible" title="登录数据库" width="480px" :close-on-click-modal="false">
      <el-alert v-if="!conns.length" title="还没有连接档案，请先到「连接」页新建" type="warning"
                :closable="false" show-icon style="margin-bottom: 12px" />
      <el-form label-width="56px" @submit.prevent>
        <el-form-item label="连接">
          <el-select v-model="loginForm.conn" filterable placeholder="选择连接" style="width: 100%">
            <el-option v-for="c in conns" :key="c.name"
                       :label="`${c.name}（${displayType(c.dialect)}）`" :value="c.name" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="loginNeedPassword" label="密码">
          <el-input v-model="loginForm.password" type="password" show-password
                    placeholder="密码（可留空，用环境变量/免密）" @keyup.enter="doLogin" />
        </el-form-item>
      </el-form>
      <el-alert v-if="loginError" :title="loginError" type="error" show-icon :closable="false" />
      <template #footer>
        <el-button @click="loginVisible = false">取消</el-button>
        <el-button type="primary" :loading="loggingIn" :disabled="!loginForm.conn"
                   @click="doLogin">连接</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { tableLabel } from '@/domainNames'

interface Conn { name: string; dialect: string; host?: string; port?: number; database?: string }
interface TableItem { display: string; name: string; schema: string; kind: string }
interface ColumnItem { name: string; type: string; nullable?: string }
interface QueryResult {
  table: string
  columns: string[]
  rows: any[][]
  row_count: number
  limit: number
  truncated: boolean
  elapsed_ms: number
}
interface FilterCond { field: string; op: string; value: string }

const OPS = [
  { value: '=', label: '等于' },
  { value: '!=', label: '不等于' },
  { value: 'contains', label: '包含' },
  { value: '>', label: '大于' },
  { value: '>=', label: '大于等于' },
  { value: '<', label: '小于' },
  { value: '<=', label: '小于等于' },
  { value: 'is_null', label: '为空' },
  { value: 'not_null', label: '不为空' }
]

const conns = ref<Conn[]>([])
const session = ref<Conn | null>(null)
const tables = ref<TableItem[]>([])
const table = ref('')
const columns = ref<ColumnItem[]>([])
const checked = ref<string[]>([])
const fieldQuery = ref('')
const onlySelected = ref(false)
const filters = ref<FilterCond[]>([])
const limit = ref(100)

const AUTO_SELECT_MAX = 20

const loadingTables = ref(false)
const running = ref(false)
const error = ref('')
const result = ref<QueryResult | null>(null)

const loginVisible = ref(false)
const loggingIn = ref(false)
const loginError = ref('')
const loginForm = reactive({ conn: '', password: '' })

const loginNeedPassword = computed(() => {
  const c = conns.value.find((x) => x.name === loginForm.conn)
  return !!c && c.dialect !== 'sqlite'
})

const visibleColumns = computed(() => {
  const q = fieldQuery.value.trim().toLowerCase()
  return columns.value.filter((c) => {
    if (onlySelected.value && !checked.value.includes(c.name)) return false
    if (!q) return true
    return c.name.toLowerCase().includes(q) || (c.type || '').toLowerCase().includes(q)
  })
})

const filtering = computed(() => !!fieldQuery.value.trim() || onlySelected.value)

function tableOptionLabel(t: any): string {
  const raw = String(t?.display || t?.name || '')
  const label = tableLabel(raw)
  return label === raw ? raw : `${label}（${raw}）`
}

function displayType(d: string) {
  const m: Record<string, string> = { postgres: 'PostgreSQL', mysql: 'MySQL', sqlite: 'SQLite' }
  return m[d] || d
}

function payload() {
  return { connection: session.value?.name || '' }
}

async function loadConns() {
  try {
    const r = await api<{ items: Conn[] }>('/connections')
    conns.value = r.items || []
  } catch (e: any) {
    error.value = e.message
  }
}

async function openLogin() {
  if (!conns.value.length) await loadConns()
  loginForm.conn = session.value?.name || loginForm.conn || (conns.value[0]?.name || '')
  loginForm.password = ''
  loginError.value = ''
  loginVisible.value = true
}

async function doLogin() {
  if (!loginForm.conn) return
  loggingIn.value = true
  loginError.value = ''
  try {
    // 登录一次即可：服务端把（只在内存里的）密码记在这个 web 会话上，切页 / 刷新不用重输
    const r = await api<{ items: TableItem[] }>('/query/login', {
      method: 'POST',
      json: { connection: loginForm.conn, password: loginForm.password || undefined }
    })
    session.value = conns.value.find((x) => x.name === loginForm.conn) || { name: loginForm.conn, dialect: '' }
    tables.value = r.items || []
    table.value = ''
    columns.value = []
    checked.value = []
    fieldQuery.value = ''
    onlySelected.value = false
    filters.value = []
    result.value = null
    error.value = ''
    loginVisible.value = false
  } catch (e: any) {
    loginError.value = e.message
  } finally {
    loggingIn.value = false
  }
}

async function disconnect() {
  try { await api('/query/logout', { method: 'POST', json: {} }) } catch { /* 已断开也无所谓 */ }
  session.value = null
  tables.value = []
  table.value = ''
  columns.value = []
  checked.value = []
  fieldQuery.value = ''
  onlySelected.value = false
  filters.value = []
  result.value = null
  error.value = ''
}

async function loadTables() {
  if (!session.value) return
  loadingTables.value = true
  error.value = ''
  try {
    const r = await api<{ items: TableItem[] }>('/query/tables', { method: 'POST', json: payload() })
    tables.value = r.items || []
    if (table.value && !tables.value.some((t) => t.display === table.value)) table.value = ''
  } catch (e: any) {
    error.value = e.message
    tables.value = []
  } finally {
    loadingTables.value = false
  }
}

async function onTableChange() {
  columns.value = []
  checked.value = []
  filters.value = []
  result.value = null
  error.value = ''
  if (!table.value) return
  try {
    const r = await api<{ table: string; columns: ColumnItem[] }>('/query/columns', {
      method: 'POST', json: { ...payload(), table: table.value }
    })
    columns.value = r.columns || []
    table.value = r.table
    fieldQuery.value = ''
    onlySelected.value = false
    // 字段多时默认不勾选：避免一次查上百列、结果表宽得没法看
    checked.value = columns.value.length <= AUTO_SELECT_MAX ? columns.value.map((c) => c.name) : []
  } catch (e: any) {
    error.value = e.message
  }
}

function checkVisible() {
  const cur = new Set(checked.value)
  for (const c of visibleColumns.value) cur.add(c.name)
  checked.value = columns.value.filter((c) => cur.has(c.name)).map((c) => c.name)
}

function clearFields() {
  checked.value = []
  onlySelected.value = false
}

function addFilter() {
  filters.value.push({ field: '', op: '=', value: '' })
}

function removeFilter(i: number) {
  filters.value.splice(i, 1)
}

function invertVisible() {
  const vis = new Set(visibleColumns.value.map((c) => c.name))
  const cur = new Set(checked.value)
  const next = new Set<string>()
  for (const c of columns.value) {
    const on = cur.has(c.name)
    if (vis.has(c.name) ? !on : on) next.add(c.name)
  }
  checked.value = columns.value.filter((c) => next.has(c.name)).map((c) => c.name)
}

async function runQuery() {
  error.value = ''
  if (columns.value.length && checked.value.length === 0) {
    ElMessage.warning('至少选择一个字段')
    return
  }
  const conds: FilterCond[] = []
  for (const f of filters.value) {
    if (!f.field) { ElMessage.warning('有条件下还没选字段'); return }
    if (f.op !== 'is_null' && f.op !== 'not_null' && String(f.value).trim() === '') {
      ElMessage.warning(`条件「${f.field}」还没填值`); return
    }
    conds.push({ field: f.field, op: f.op, value: f.value })
  }
  running.value = true
  try {
    result.value = await api<QueryResult>('/query/rows', {
      method: 'POST',
      json: { ...payload(), table: table.value, fields: checked.value, limit: limit.value, filters: conds }
    })
    if (!result.value?.row_count) ElMessage.info('查询成功，但没有数据')
  } catch (e: any) {
    result.value = null
    error.value = e.message
  } finally {
    running.value = false
  }
}

async function restore() {
  // 切页 / 刷新后：如果这个 web 会话里之前登录过数据库，直接恢复连接状态
  try {
    const r = await api<{ connection: string | null }>('/query/session')
    if (r.connection) {
      session.value = conns.value.find((x) => x.name === r.connection) || { name: r.connection, dialect: '' }
      await loadTables()
    }
  } catch { /* 没登录过数据库，忽略 */ }
}

onMounted(async () => {
  await loadConns()
  await restore()
})
</script>

<style scoped>
.login-tip { padding: 46px 0; text-align: center; }
.login-tip .big { font-size: 16px; font-weight: 600; margin: 0 0 6px; }
.login-tip .hint { margin: 0 0 16px; display: block; }

.conn-bar :deep(.el-card__body) { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.conn-info { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.conn-actions { display: flex; gap: 6px; }
.type-chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; }
.type-chip .dot { width: 8px; height: 8px; border-radius: 50%; background: #999; }
.type-chip.postgres .dot { background: #336791; }
.type-chip.mysql .dot { background: #00758f; }
.type-chip.sqlite .dot { background: #003b57; }

.builder { margin-top: 14px; }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.hint { color: var(--sg-muted); font-size: 12px; }
.kind { float: right; color: var(--sg-muted); font-size: 12px; margin-left: 12px; }
.fields { width: 100%; }
.conds { width: 100%; }
.cond-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
.cond-actions { display: flex; align-items: center; gap: 8px; }
.fields-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.field-search { width: 200px; }
.field-box { border: 1px solid var(--sg-line); border-radius: 8px; padding: 6px 12px; background: var(--sg-bg); }
.field-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 2px 12px; max-height: 208px; overflow: auto; }
.field-grid :deep(.el-checkbox) { margin-right: 0; height: 28px; min-width: 0; overflow: hidden; }
.field-grid :deep(.el-checkbox__label) { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.cname { font-size: 13px; }
.no-hit { padding: 10px 0; }
.hint.warn { color: #b88230; margin-top: 6px; }
.res-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.null { color: var(--sg-muted); font-style: italic; font-size: 12px; }
</style>
