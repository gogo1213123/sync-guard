<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据查询</h2>
        <div class="desc">选连接、选表、勾字段就能看数据；只读，不会改库</div>
      </div>
    </div>

    <el-card shadow="never" class="builder">
      <el-form label-width="64px" @submit.prevent>
        <el-form-item label="连接">
          <div class="row">
            <el-select v-model="connName" placeholder="选择连接" filterable style="width: 280px"
                       @change="onConnChange">
              <el-option v-for="c in conns" :key="c.name"
                         :label="`${c.name}（${displayType(c.dialect)}）`" :value="c.name" />
            </el-select>
            <el-input v-if="needPassword" v-model="password" type="password" show-password
                      placeholder="密码（可留空，用环境变量/免密）" style="width: 260px" />
            <el-button :loading="loadingTables" :disabled="!connName" @click="loadTables">加载表</el-button>
          </div>
        </el-form-item>

        <el-form-item label="表名">
          <div class="row">
            <el-select v-model="table" filterable allow-create default-first-option
                       :placeholder="tables.length ? '选择表，或直接输入表名' : '点「加载表」取表清单，或直接输入表名'"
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
            <el-button type="primary" :loading="running" :disabled="!connName || !table"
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
      还没有查询结果。选一个连接，选表、勾字段，然后点「查询」。
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

interface Conn { name: string; dialect: string }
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
const connName = ref('')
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

const current = computed(() => conns.value.find((c) => c.name === connName.value))
const needPassword = computed(() => !!current.value && current.value.dialect !== 'sqlite')

function displayType(d: string) {
  const m: Record<string, string> = { postgres: 'PostgreSQL', mysql: 'MySQL', sqlite: 'SQLite' }
  return m[d] || d
}

function payload() {
  return { connection: connName.value, password: password.value || undefined }
}

async function loadConns() {
  try {
    const r = await api<{ items: Conn[] }>('/connections')
    conns.value = r.items || []
    if (conns.value.length && !connName.value) {
      connName.value = conns.value[0].name
      await onConnChange()
    }
  } catch (e: any) {
    error.value = e.message
  }
}

async function onConnChange() {
  tables.value = []
  table.value = ''
  columns.value = []
  checked.value = []
  result.value = null
  error.value = ''
  if (needPassword.value) return   // 等用户填密码后点「加载表」
  await loadTables()
}

async function loadTables() {
  if (!connName.value) return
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
.builder { margin-bottom: 4px; }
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
