<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据报表</h2>
        <div class="desc">白名单只读报表（reports/*.yaml 定义）· 左侧选报表，右侧看图表与明细</div>
      </div>
      <div class="toolbar">
        <span class="muted">行数上限</span>
        <el-select v-model="limit" style="width: 120px" @change="onLimitChange">
          <el-option :value="0" label="按报表定义" />
          <el-option :value="10" label="10" />
          <el-option :value="20" label="20" />
          <el-option :value="50" label="50" />
        </el-select>
        <el-button :loading="loading" @click="reload">刷新</el-button>
      </div>
    </div>

    <div class="report-layout">
      <el-card shadow="never" class="rep-side">
        <template #header>
          <div class="card-head"><b>报表列表</b><span class="hint">{{ reports.length }} 个</span></div>
        </template>
        <div v-if="reports.length" class="rep-list">
          <button v-for="r in reports" :key="r.name" class="rep-item" :class="{ on: r.name === active }" @click="pick(r.name)">
            <div class="rep-title">{{ r.title }}</div>
            <div class="rep-desc">{{ r.description || r.name }}</div>
          </button>
        </div>
        <div v-else class="empty-tip">暂无报表 —— 在 reports/ 目录添加 *.yaml 报表定义</div>
      </el-card>

      <div class="rep-main">
        <el-card v-if="report" v-loading="loading" shadow="never">
          <template #header>
            <div class="card-head">
              <b>{{ report.title }}</b>
              <span class="hint">{{ report.description }}</span>
            </div>
          </template>

          <template v-if="rows.length && chartCol">
            <div class="chart-title">
              <b>{{ chartCol }}</b>
              <span class="muted">横向条形图（按最大值归一化，共 {{ rows.length }} 行）</span>
            </div>
            <div class="chart">
              <div v-for="(r, i) in rows" :key="i" class="bar-row">
                <div class="bar-label" :title="labelOf(r, i)">{{ labelOf(r, i) }}</div>
                <div class="bar-track">
                  <div class="bar-fill" :style="{ width: pctOf(r) + '%' }" />
                </div>
                <div class="bar-val">{{ fmt(r[chartCol]) }}</div>
              </div>
            </div>
          </template>
          <div v-else class="empty-tip">{{ rows.length ? '该报表没有数值列，暂不绘图' : '该报表暂无数据' }}</div>
        </el-card>

        <el-card v-if="report" shadow="never" style="margin-top: 14px">
          <template #header><b>明细（{{ report.columns.length }} 列 · {{ rows.length }} 行）</b></template>
          <el-table v-if="rows.length" :data="rows" size="small" max-height="420">
            <el-table-column v-for="c in report.columns" :key="c" :label="c" min-width="110">
              <template #default="{ row }">
                <span :class="{ mono: isText(row[c]) }">{{ fmt(row[c]) }}</span>
              </template>
            </el-table-column>
          </el-table>
          <div v-else class="empty-tip">暂无明细</div>
        </el-card>

        <el-card v-if="!report && !loading" shadow="never">
          <div class="empty-tip">从左侧选择一个报表</div>
        </el-card>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const reports = ref<any[]>([])
const active = ref('')
const limit = ref(0)
const report = ref<any>(null)
const loading = ref(false)

const rows = computed<any[]>(() => report.value?.rows || [])
const columns = computed<string[]>(() => report.value?.columns || [])

/** 第一列数值列：该列所有非空值都是 number */
const chartCol = computed(() => {
  for (const c of columns.value) {
    const vals = rows.value.map((r: any) => r[c]).filter((v: any) => v !== null && v !== undefined && v !== '')
    if (vals.length && vals.every((v: any) => typeof v === 'number' && Number.isFinite(v))) return c
  }
  return ''
})

const chartMax = computed(() => {
  const c = chartCol.value
  if (!c) return 0
  const nums = rows.value.map((r: any) => Number(r[c])).filter((n: number) => Number.isFinite(n))
  return nums.length ? Math.max(...nums) : 0
})

/** 按最大值归一化 → 宽度百分比；非正数 / 无最大值时不画条 */
function pctOf(r: any): number {
  const c = chartCol.value
  if (!c) return 0
  const v = Number(r[c])
  const max = chartMax.value
  if (!Number.isFinite(v) || max <= 0 || v <= 0) return 0
  return Math.max(2, Math.round((v / max) * 100))
}

function labelOf(r: any, i: number): string {
  const c = columns.value.find((x: string) => x !== chartCol.value)
  const v = c ? r[c] : null
  return v === null || v === undefined || v === '' ? `#${i + 1}` : String(v)
}

function isText(v: any): boolean {
  return typeof v === 'string'
}

function fmt(v: any): string {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(Number(v.toFixed(2)))
  return String(v)
}

async function loadList() {
  try {
    const r = await api<any>('/reports')
    reports.value = r.items || []
  } catch (e: any) {
    reports.value = []
    ElMessage.error(e.message || '报表列表加载失败')
  }
}

async function loadReport() {
  if (!active.value) { report.value = null; return }
  loading.value = true
  try {
    const q = limit.value > 0 ? `?limit=${limit.value}` : ''
    const r = await api<any>(`/reports/${encodeURIComponent(active.value)}${q}`)
    report.value = r.report || null
  } catch (e: any) {
    report.value = null
    ElMessage.error(e.message || '报表加载失败')
  } finally {
    loading.value = false
  }
}

function remember(name: string) {
  try { active.value = name; localStorage.setItem('sg-report', name) } catch { active.value = name }
}

function pick(name: string) {
  if (active.value === name) return
  remember(name)
  loadReport()
}

function onLimitChange() {
  loadReport()
}

async function reload() {
  await loadList()
  if (!reports.value.some((r: any) => r.name === active.value)) {
    active.value = reports.value.length ? reports.value[0].name : ''
    if (active.value) remember(active.value)
  }
  await loadReport()
}

onMounted(async () => {
  await loadList()
  let saved = ''
  try { saved = localStorage.getItem('sg-report') || '' } catch { saved = '' }
  if (saved && reports.value.some((r: any) => r.name === saved)) active.value = saved
  else if (reports.value.length) remember(reports.value[0].name)
  await loadReport()
})
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.card-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.hint { color: var(--sg-muted); font-size: 12px; }

.report-layout { display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 16px; align-items: start; }
@media (max-width: 900px) { .report-layout { grid-template-columns: 1fr; } }

.rep-side :deep(.el-card__body) { padding: 8px; }
.rep-list { display: flex; flex-direction: column; gap: 4px; }
.rep-item {
  display: block; width: 100%; text-align: left; font: inherit; color: var(--sg-text);
  border: 1px solid transparent; background: transparent; border-radius: 10px;
  padding: 9px 10px; cursor: pointer; transition: background .15s ease, border-color .15s ease;
}
.rep-item:hover { background: var(--sg-primary-soft); }
.rep-item.on { background: var(--sg-primary-soft); border-color: var(--sg-primary); }
.rep-title { font-size: 13px; font-weight: 600; color: var(--sg-text); }
.rep-desc {
  font-size: 12px; color: var(--sg-muted); margin-top: 3px; line-height: 1.45;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}

.chart-title { display: flex; align-items: baseline; gap: 10px; margin-bottom: 12px; font-size: 13px; }
.chart { display: flex; flex-direction: column; gap: 8px; }
.bar-row { display: grid; grid-template-columns: 96px minmax(0, 1fr) 88px; align-items: center; gap: 10px; }
.bar-label { font-size: 12px; color: var(--sg-text-2); text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar-track { height: 16px; border-radius: 8px; background: var(--sg-bg-soft); overflow: hidden; }
.bar-fill { height: 100%; border-radius: 8px; background: var(--sg-grad-primary); transition: width .25s ease; }
.bar-val { font-size: 12px; color: var(--sg-text-2); font-variant-numeric: tabular-nums; }
</style>
