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
        <p class="big">还没有连接数据库</p>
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
                <el-option v-for="t in tables" :key="t.display" :label="t.display" :value="t.display">
                  <span>{{ t.display }}</span>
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
                  <el-button link type="primary" size="small" @click="checkAll">全选</el-button>
                  <el-button link size="small" @click="checked = []">清空</el-button>
                  <span class="hint">已选 {{ checked.length }} / {{ columns.length }}</span>
                </div>
                <el-checkbox-group v-model="checked" class="field-grid">
                  <el-checkbox v-for="c in columns" :key="c.name" :value="c.name">
                    {{ c.name }}<span class="col-type">{{ c.type }}</span>
                  </el-checkbox>
                </el-checkbox-group>
              </template>
              <span v-else class="hint">选好表名后会自动带出字段；也可以不选，默认查全部字段</span>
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

const conns = ref<Conn[]>([])
const session = ref<Conn | null>(null)
const password = ref('')
const tables = ref<TableItem[]>([])
const table = ref('')
const columns = ref<ColumnItem[]>([])
const checked = ref<string[]>([])
const limit = ref(100)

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

function displayType(d: string) {
  const m: Record<string, string> = { postgres: 'PostgreSQL', mysql: 'MySQL', sqlite: 'SQLite' }
  return m[d] || d
}

function payload() {
  return { connection: session.value?.name || '', password: password.value || undefined }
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
    const r = await api<{ items: TableItem[] }>('/query/tables', {
      method: 'POST',
      json: { connection: loginForm.conn, password: loginForm.password || undefined }
    })
    session.value = conns.value.find((x) => x.name === loginForm.conn) || { name: loginForm.conn, dialect: '' }
    password.value = loginForm.password
    tables.value = r.items || []
    table.value = ''
    columns.value = []
    checked.value = []
    result.value = null
    error.value = ''
    loginVisible.value = false
  } catch (e: any) {
    loginError.value = e.message
  } finally {
    loggingIn.value = false
  }
}

function disconnect() {
  session.value = null
  password.value = ''
  tables.value = []
  table.value = ''
  columns.value = []
  checked.value = []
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
  result.value = null
  error.value = ''
  if (!table.value) return
  try {
    const r = await api<{ table: string; columns: ColumnItem[] }>('/query/columns', {
      method: 'POST', json: { ...payload(), table: table.value }
    })
    columns.value = r.columns || []
    table.value = r.table
    checked.value = columns.value.map((c) => c.name)
  } catch (e: any) {
    error.value = e.message
  }
}

function checkAll() { checked.value = columns.value.map((c) => c.name) }

async function runQuery() {
  error.value = ''
  if (columns.value.length && checked.value.length === 0) {
    ElMessage.warning('至少选择一个字段')
    return
  }
  running.value = true
  try {
    result.value = await api<QueryResult>('/query/rows', {
      method: 'POST',
      json: { ...payload(), table: table.value, fields: checked.value, limit: limit.value }
    })
    if (!result.value?.row_count) ElMessage.info('查询成功，但没有数据')
  } catch (e: any) {
    result.value = null
    error.value = e.message
  } finally {
    running.value = false
  }
}

onMounted(loadConns)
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
.fields-bar { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }
.field-grid { display: flex; flex-wrap: wrap; gap: 2px 14px; max-height: 220px; overflow: auto; }
.field-grid :deep(.el-checkbox) { margin-right: 0; height: 26px; }
.col-type { color: var(--sg-muted); font-size: 11px; margin-left: 5px; }
.res-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.null { color: var(--sg-muted); font-style: italic; font-size: 12px; }
</style>
