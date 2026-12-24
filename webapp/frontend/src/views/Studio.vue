<template>
  <div class="studio">
    <!-- 左：资源树（工作流 / 表 / 作业类型） -->
    <aside class="tree-pane">
      <div class="ptabs">
        <button v-for="t in tabs" :key="t" class="ptab" :class="{ on: tab === t }" @click="tab = t">{{ t }}</button>
      </div>
      <div class="tsearch">
        <el-input v-model="q" size="small" placeholder="搜索工作流 / 作业 / 表" clearable>
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
      </div>
      <div class="tree-wrap">
        <el-tree ref="treeRef" :data="treeData" node-key="id" :props="{ label: 'label', children: 'children' }"
                 default-expand-all highlight-current :expand-on-click-node="false" @node-click="onNodeClick">
          <template #default="{ data }">
            <span class="tn">
              <span class="tn-ic" :class="data.kind">
                <el-icon v-if="data.kind === 'job'" :size="11"><SetUp /></el-icon>
                <el-icon v-else-if="data.kind === 'table'" :size="11"><Grid /></el-icon>
                <el-icon v-else :size="12"><Files /></el-icon>
              </span>
              <span class="tn-lb">{{ data.label }}</span>
              <span v-if="data.count" class="tn-ct">{{ data.count }}</span>
            </span>
          </template>
        </el-tree>
        <div v-if="!treeData.length" class="tree-empty">没有匹配项</div>
      </div>
      <div class="pane-foot muted">{{ jobCount }} 个作业 · {{ flowCount }} 条工作流</div>
    </aside>

    <!-- 中：流程画布 -->
    <section class="canvas-pane">
      <div class="cbar">
        <div class="cbar-l">
          <b>{{ activeFlow || '全部作业' }}</b>
          <span class="muted">{{ activeRoot ? '源表 ' + activeRoot + ' · ' : '' }}{{ laid.length }} 个作业 · 血缘来自 jobs/*.yaml</span>
        </div>
        <div class="cbar-r">
          <span v-for="lg in legend" :key="lg.k" class="lg"><i :class="lg.k" />{{ lg.t }}</span>
          <span class="vsep" />
          <el-button text size="small" @click="zoomBy(-0.1)">−</el-button>
          <span class="zval">{{ Math.round(zoom * 100) }}%</span>
          <el-button text size="small" @click="zoomBy(0.1)">＋</el-button>
          <el-button size="small" @click="fitView">适应</el-button>
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>

      <div ref="vp" class="canvas">
        <div v-if="!laid.length && !loading" class="canvas-empty">当前工作流没有作业。</div>
        <div v-else class="flow-wrap" :style="{ width: flowW * zoom + 'px', height: flowH * zoom + 'px' }">
          <div class="canvas-flow" :style="{ width: flowW + 'px', height: flowH + 'px', transform: 'scale(' + zoom + ')' }">
            <svg class="edges" :width="flowW" :height="flowH">
              <defs>
                <marker id="arw" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
                  <path d="M0,0 L7,3.5 L0,7 z" fill="#a7b3c6" />
                </marker>
              </defs>
              <path v-for="(p, i) in paths" :key="i" :d="p.d" class="edge" :class="{ hl: p.hl }" marker-end="url(#arw)" />
            </svg>
            <div v-for="n in laid" :key="n.id" class="fnode" :class="[n.type, { on: selected === n.id }]"
                 :style="{ left: n.x + 'px', top: n.y + 'px', width: NODE_W + 'px', height: NODE_H + 'px' }"
                 @click="selectNode(n.id)">
              <span class="chip" :class="n.type">{{ n.badge }}</span>
              <span class="fbody">
                <span class="nm" :title="n.id">{{ n.label }}</span>
                <span class="nsub mono">{{ n.id }} · {{ n.target }}</span>
              </span>
              <span class="dot" :class="n.state" :title="n.tip">{{ n.state === 'ok' ? '✓' : '·' }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="cfoot muted">每个方块是一个作业（jobs/*.yaml）；连线 = 上游作业的目标表被下游作业当作源表；点方块看右侧属性。</div>
    </section>

    <!-- 右：属性 -->
    <aside class="insp-pane">
      <template v-if="cur">
        <div class="insp-head">
          <span class="chip big" :class="cur.type">{{ cur.badge }}</span>
          <div class="ih-txt">
            <div class="ih-name">{{ jobLabel(cur.id) }}</div>
            <div class="muted"><span class="mono">{{ cur.id }}</span> · {{ cur.typeLabel }} · {{ cur.layer || '未分层' }}</div>
          </div>
        </div>
        <div v-if="cur.desc" class="insp-desc">{{ cur.desc }}</div>

        <div class="insp-sec">
          <div class="sec-t">表流向</div>
          <div class="flowline">
            <span :title="cur.src.join(' , ')">{{ cur.src.map(tableLabel).join(' , ') || '—' }}</span>
            <span class="arrow">→</span>
            <span :title="cur.tgt.join(' , ')">{{ cur.tgt.map(tableLabel).join(' , ') || '—' }}</span>
          </div>
          <div class="jc-meta muted">
            <span v-if="cur.fields">{{ cur.fields }} 字段</span>
            <span v-if="cur.writeMode">写模式 {{ cur.writeMode }}</span>
            <span v-if="cur.cron">调度 {{ cur.cron }}</span>
            <span v-else>未配调度</span>
          </div>
        </div>

        <div class="insp-sec">
          <div class="sec-t">上游作业（{{ cur.ups.length }}）</div>
          <div class="chips">
            <button v-for="u in cur.ups" :key="u" class="chipbtn" :title="u" @click="selectNode(u)">{{ jobLabel(u) }}</button>
            <span v-if="!cur.ups.length" class="muted">—</span>
          </div>
        </div>

        <div class="insp-sec">
          <div class="sec-t">下游作业（{{ cur.downs.length }}）</div>
          <div class="chips">
            <button v-for="d in cur.downs" :key="d" class="chipbtn" :title="d" @click="selectNode(d)">{{ jobLabel(d) }}</button>
            <span v-if="!cur.downs.length" class="muted">—</span>
          </div>
        </div>

        <div class="insp-sec">
          <div class="sec-t">最近运行</div>
          <div v-if="cur.run">
            <el-tag size="small" :type="cur.run.status === 'committed' ? 'success' : 'warning'">{{ cur.run.status }}</el-tag>
            <div class="jc-meta muted">
              <span class="mono">{{ cur.run.batch_id }}</span>
              <span>{{ cur.run.rows_written }} 行</span>
              <span>{{ cur.run.started_at }}</span>
            </div>
          </div>
          <div v-else class="muted">没有找到该作业的运行记录</div>
        </div>

        <div class="insp-actions">
          <el-button size="small" @click="router.push('/jobs')">去「作业」页</el-button>
          <el-button size="small" @click="router.push('/runs')">运行记录</el-button>
        </div>
      </template>
      <div v-else class="insp-empty muted">在左侧或画布上选一个作业，查看它的属性、上下游与最近运行。</div>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Files, Grid, Search, SetUp } from '@element-plus/icons-vue'
import { api } from '@/api'
import { jobLabel, tableLabel } from '@/domainNames'

interface LinEdge { from: string; to: string; kind: string; name: string; label?: string }
interface JobItem {
  id: string; name?: string; type?: string; description?: string
  write_mode?: string | null; field_count?: number | null
}
interface RunItem { job: string; status: string; batch_id: string; rows_written?: number; started_at?: string }

const NODE_W = 224
const NODE_H = 48
const HGAP = 30
const VGAP = 64
const PADX = 30
const PADY = 26

const JOB_TYPES = ['sync', 'mapping', 'join', 'indicator', 'aggregate']
const TYPE_LABEL: Record<string, string> = { sync: '同步作业', mapping: '映射作业', join: '融合作业', indicator: '指标作业', aggregate: '聚合作业' }
const TYPE_BADGE: Record<string, string> = { sync: '同步', mapping: '映射', join: '融合', indicator: '指标', aggregate: '聚合' }
const FLOW_ALIAS: Record<string, string> = { src_visit_diag: '门诊诊断数据流', src_lab_report: '检验指标数据流' }

const router = useRouter()
const loading = ref(false)
const layers = ref<any[]>([])
const edges = ref<LinEdge[]>([])
const jobs = ref<JobItem[]>([])
const runs = ref<RunItem[]>([])
const schedMap = ref<Record<string, string>>({})
const q = ref('')
const tab = ref('工作流')
const tabs = ['工作流', '表', '作业类型']
const zoom = ref(1)
const selected = ref('')
const activeFlow = ref('')
const treeRef = ref<any>(null)
const vp = ref<HTMLElement | null>(null)

const legend = [
  { k: 'sync', t: '同步' }, { k: 'mapping', t: '映射' }, { k: 'join', t: '融合' },
  { k: 'indicator', t: '指标' }, { k: 'aggregate', t: '聚合' }
]

/** 作业元数据：/jobs + 血缘边补全 (src/tgt 表) */
const jobMeta = computed(() => {
  const m: Record<string, { id: string; type: string; src: string[]; tgt: string[]; desc: string; fields: number | null; writeMode: string }> = {}
  for (const j of jobs.value) {
    const key = j.name || j.id
    m[key] = { id: key, type: j.type || 'sync', src: [], tgt: [], desc: j.description || '',
      fields: j.field_count ?? null, writeMode: j.write_mode || '' }
  }
  for (const e of edges.value) {
    if (!m[e.name]) m[e.name] = { id: e.name, type: e.kind || 'sync', src: [], tgt: [], desc: '', fields: null, writeMode: '' }
    if (!m[e.name].src.includes(e.from)) m[e.name].src.push(e.from)
    if (!m[e.name].tgt.includes(e.to)) m[e.name].tgt.push(e.to)
  }
  return m
})
const jobCount = computed(() => Object.keys(jobMeta.value).length)

/** 作业级依赖：A 的目标表 = B 的源表 */
const jobDeps = computed(() => {
  const out: { from: string; to: string }[] = []
  const prod: Record<string, string[]> = {}
  const cons: Record<string, string[]> = {}
  for (const e of edges.value) {
    ;(prod[e.to] = prod[e.to] || []).push(e.name)
    ;(cons[e.from] = cons[e.from] || []).push(e.name)
  }
  const seen = new Set<string>()
  for (const t of Object.keys(prod)) {
    for (const a of new Set(prod[t])) for (const b of new Set(cons[t] || [])) {
      if (a === b) continue
      const k = a + '\u0000' + b
      if (seen.has(k)) continue
      seen.add(k)
      out.push({ from: a, to: b })
    }
  }
  return out
})

/** 工作流 = 连通分量（共享表即连边），名字取根源表 */
const workflows = computed(() => {
  const ids = Object.keys(jobMeta.value)
  const parent: Record<string, string> = {}
  const find = (x: string): string => (parent[x] === x ? x : (parent[x] = find(parent[x])))
  for (const id of ids) parent[id] = id
  const byTable: Record<string, string[]> = {}
  for (const e of edges.value) {
    ;(byTable[e.from] = byTable[e.from] || []).push(e.name)
    ;(byTable[e.to] = byTable[e.to] || []).push(e.name)
  }
  for (const t of Object.keys(byTable)) {
    const arr = [...new Set(byTable[t])].filter(x => x in parent)
    for (let i = 1; i < arr.length; i++) parent[find(arr[i])] = find(arr[0])
  }
  const groups: Record<string, string[]> = {}
  for (const id of ids) { const r = find(id); (groups[r] = groups[r] || []).push(id) }
  return Object.values(groups).map(js => {
    const srcSet = new Set<string>(); const tgtSet = new Set<string>()
    for (const e of edges.value) if (js.includes(e.name)) { srcSet.add(e.from); tgtSet.add(e.to) }
    const roots = [...srcSet].filter(t => !tgtSet.has(t)).sort()
    const key = roots.join('+') || [...srcSet][0] || js[0]
    const label = roots.length ? roots.map(r => FLOW_ALIAS[r] || r).join(' + ')
      : (FLOW_ALIAS[key] || key)
    return { id: 'wf:' + key, label, root: roots.join(', ') || key, jobs: js.slice().sort() }
  }).sort((a, b) => b.jobs.length - a.jobs.length || a.label.localeCompare(b.label))
})
const flowCount = computed(() => workflows.value.length)

const activeJobs = computed(() => {
  const wf = workflows.value.find(w => w.label === activeFlow.value)
  return wf ? wf.jobs : Object.keys(jobMeta.value)
})

const activeRoot = computed(() => workflows.value.find(w => w.label === activeFlow.value)?.root || '')

const statusByJob = computed<Record<string, string>>(() => {
  const m: Record<string, string> = {}
  for (const r of runs.value) if (r.job && !(r.job in m)) m[r.job] = r.status
  return m
})

const layerOfJob = computed<Record<string, string>>(() => {
  const m: Record<string, string> = {}
  for (const id of Object.keys(jobMeta.value)) {
    const tg = jobMeta.value[id].tgt
    for (const l of layers.value) for (const t of l.tables || []) if (tg.includes(t)) m[id] = l.layer
  }
  return m
})

const layout = computed(() => {
  const list = activeJobs.value
  const set = new Set(list)
  const deps = jobDeps.value.filter(d => set.has(d.from) && set.has(d.to))
  const indeg: Record<string, number> = {}
  const adj: Record<string, string[]> = {}
  for (const n of list) { indeg[n] = 0; adj[n] = [] }
  for (const d of deps) { adj[d.from].push(d.to); indeg[d.to] += 1 }

  const rank: Record<string, number> = {}
  const queue: string[] = []
  for (const n of list) if (!indeg[n]) { queue.push(n); rank[n] = 0 }
  const deg = { ...indeg }
  let guard = 0
  while (queue.length && guard++ < 5000) {
    const u = queue.shift() as string
    for (const v of adj[u]) {
      rank[v] = Math.max(rank[v] ?? 0, (rank[u] ?? 0) + 1)
      deg[v] -= 1
      if (deg[v] === 0) queue.push(v)
    }
  }
  for (const n of list) if (rank[n] === undefined) rank[n] = 0

  const byRank: Record<number, string[]> = {}
  for (const n of list) (byRank[rank[n]] = byRank[rank[n]] || []).push(n)
  const rks = Object.keys(byRank).map(Number).sort((a, b) => a - b)
  for (const r of rks) byRank[r].sort()
  let maxCols = 1
  for (const r of rks) maxCols = Math.max(maxCols, byRank[r].length)
  const rows = (rks.length ? rks[rks.length - 1] : 0) + 1
  const flowW = Math.max(420, maxCols * NODE_W + (maxCols - 1) * HGAP + PADX * 2)
  const flowH = Math.max(300, rows * NODE_H + (rows - 1) * VGAP + PADY * 2)

  const pos: Record<string, { x: number; y: number }> = {}
  for (const r of rks) {
    const row = byRank[r]
    const rowW = row.length * NODE_W + (row.length - 1) * HGAP
    const x0 = (flowW - rowW) / 2
    row.forEach((n, i) => { pos[n] = { x: x0 + i * (NODE_W + HGAP), y: PADY + r * (NODE_H + VGAP) } })
  }

  const nodes = list.map(n => {
    const meta = jobMeta.value[n]
    const st = statusByJob.value[n] || ''
    return {
      id: n, x: pos[n]?.x ?? 0, y: pos[n]?.y ?? 0, rank: rank[n] ?? 0,
      type: meta?.type || 'sync', badge: TYPE_BADGE[meta?.type || 'sync'] || '同步',
      label: jobLabel(n),
      target: (meta?.tgt || []).join(', ') || '—',
      state: st === 'committed' ? 'ok' : (st ? 'fail' : 'none'),
      tip: st ? `最近运行：${st}` : '没有运行记录'
    }
  })

  const paths = deps.map(d => {
    const a = pos[d.from]; const b = pos[d.to]
    if (!a || !b) return null
    const x1 = a.x + NODE_W / 2; const y1 = a.y + NODE_H
    const x2 = b.x + NODE_W / 2; const y2 = b.y
    const dstr = x1 === x2 ? `M ${x1} ${y1} L ${x2} ${y2}`
      : `M ${x1} ${y1} L ${x1} ${(y1 + y2) / 2} L ${x2} ${(y1 + y2) / 2} L ${x2} ${y2}`
    return { d: dstr, from: d.from, to: d.to, hl: d.from === selected.value || d.to === selected.value }
  }).filter(Boolean) as { d: string; from: string; to: string; hl: boolean }[]

  return { flowW, flowH, nodes, paths }
})
const laid = computed(() => layout.value.nodes)
const paths = computed(() => layout.value.paths)
const flowW = computed(() => layout.value.flowW)
const flowH = computed(() => layout.value.flowH)

const cur = computed(() => {
  const id = selected.value
  const m = jobMeta.value[id]
  if (!id || !m) return null
  return {
    id, type: m.type, typeLabel: TYPE_LABEL[m.type] || m.type, badge: TYPE_BADGE[m.type] || '同步',
    desc: m.desc, src: m.src, tgt: m.tgt, fields: m.fields, writeMode: m.writeMode,
    layer: layerOfJob.value[id] || '',
    cron: schedMap.value[id] || '',
    ups: jobDeps.value.filter(d => d.to === id).map(d => d.from),
    downs: jobDeps.value.filter(d => d.from === id).map(d => d.to),
    run: runs.value.find(r => r.job === id) || null
  }
})

const treeData = computed(() => {
  const kw = q.value.trim().toLowerCase()
  const hit = (s: string) => !kw || s.toLowerCase().includes(kw)
  const out: any[] = []
  if (tab.value === '工作流') {
    for (const w of workflows.value) {
      const jb = hit(w.label) ? w.jobs : w.jobs.filter(hit)
      if (!jb.length) continue
      out.push({ id: w.id, label: w.label, kind: 'flow', count: jb.length,
        children: jb.map(j => ({ id: 'j:' + j, label: jobLabel(j), kind: 'job' })) })
    }
  } else if (tab.value === '表') {
    for (const l of layers.value) {
      const tb = (l.tables || []).filter(hit)
      if (!tb.length) continue
      out.push({ id: 'l:' + l.layer, label: l.layer, kind: 'layer', count: tb.length,
        children: tb.map((t: string) => ({ id: 't:' + t, label: tableLabel(t), kind: 'table' })) })
    }
  } else {
    for (const ty of JOB_TYPES) {
      const jb = Object.keys(jobMeta.value).filter(id => jobMeta.value[id].type === ty && hit(id))
      if (!jb.length) continue
      out.push({ id: 'ty:' + ty, label: TYPE_LABEL[ty], kind: 'type', count: jb.length,
        children: jb.map(j => ({ id: 'j:' + j, label: jobLabel(j), kind: 'job' })) })
    }
  }
  return out
})

function onNodeClick(data: any) {
  if (data.kind === 'flow') {
    activeFlow.value = data.label
    const first = (data.children && data.children[0] && data.children[0].label) || ''
    if (first) selectNode(first, false)
    nextTick(fitView)
  } else if (data.kind === 'job') {
    focusJob(data.label)
  } else if (data.kind === 'table') {
    const e = edges.value.find(x => x.to === data.label) || edges.value.find(x => x.from === data.label)
    if (e) focusJob(e.name)
  }
}

function focusJob(id: string) {
  const wf = workflows.value.find(w => w.jobs.includes(id))
  if (wf && wf.label !== activeFlow.value) {
    activeFlow.value = wf.label
    nextTick(fitView)
  }
  selectNode(id)
}

function selectNode(id: string, syncTree = true) {
  if (!id) return
  selected.value = id
  if (syncTree) nextTick(() => treeRef.value?.setCurrentKey('j:' + id))
}

function zoomBy(d: number) {
  zoom.value = Math.min(1.5, Math.max(0.5, Math.round((zoom.value + d) * 10) / 10))
}

function fitView() {
  const el = vp.value
  if (!el) return
  const z = Math.min(1, (el.clientWidth - 24) / flowW.value)
  zoom.value = Math.max(0.5, Math.round(z * 100) / 100)
  nextTick(() => { el.scrollLeft = 0; el.scrollTop = 0 })
}

async function load() {
  loading.value = true
  try {
    const [l, li, j, r, s] = await Promise.all([
      api<any>('/layers'),
      api<any>('/metadata/lineage'),
      api<any>('/jobs'),
      api<any>('/runs?limit=50'),
      api<any>('/schedules').catch(() => ({ jobs: [] }))
    ])
    layers.value = l.layers || []
    edges.value = li.edges || []
    jobs.value = j.items || []
    runs.value = r.items || []
    const sm: Record<string, string> = {}
    for (const x of s.jobs || []) {
      const nm = x.name || x.id
      if (nm && x.schedule && x.schedule.cron) sm[nm] = x.schedule.cron
    }
    schedMap.value = sm

    if (!activeFlow.value || !workflows.value.some(w => w.label === activeFlow.value)) {
      activeFlow.value = workflows.value[0]?.label || ''
    }
    if (!selected.value || !jobMeta.value[selected.value]) {
      selected.value = activeJobs.value[0] || ''
    }
    nextTick(() => {
      fitView()
      if (selected.value) treeRef.value?.setCurrentKey('j:' + selected.value)
    })
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.studio { display: flex; height: calc(100vh - 52px); background: var(--sg-panel); }

/* ---- 左：资源树 ---- */
.tree-pane { width: 236px; flex: none; display: flex; flex-direction: column; border-right: 1px solid var(--sg-line); background: var(--sg-panel); min-height: 0; }
.ptabs { display: flex; gap: 2px; padding: 8px 10px 0; }
.ptab { border: none; background: transparent; cursor: pointer; font-size: 12.5px; color: var(--sg-muted); padding: 5px 10px; border-bottom: 2px solid transparent; }
.ptab.on { color: var(--sg-primary); font-weight: 600; border-bottom-color: var(--sg-primary); }
.tsearch { padding: 8px 10px 6px; }
.tree-wrap { flex: 1; overflow: auto; padding: 0 4px 8px; min-height: 0; }
.tree-wrap :deep(.el-tree) { background: transparent; --el-tree-node-hover-bg-color: var(--sg-primary-soft); font-size: 12.5px; color: var(--sg-text-2); }
.tree-wrap :deep(.el-tree-node__content) { height: 30px; border-radius: 7px; }
.tree-wrap :deep(.el-tree-node.is-current > .el-tree-node__content) { background: var(--sg-primary-soft); color: var(--sg-primary); font-weight: 600; }
.tn { display: flex; align-items: center; gap: 7px; flex: 1; min-width: 0; }
.tn-ic { width: 17px; height: 17px; border-radius: 4px; display: grid; place-items: center; color: #fff; flex: none; }
.tn-ic.flow { background: var(--sg-grad-primary); }
.tn-ic.layer { background: var(--sg-grad-primary); }
.tn-ic.type { background: var(--sg-grad-amber); }
.tn-ic.table { background: var(--sg-grad-cyan); }
.tn-ic.job { background: var(--sg-grad-violet); }
.tn-lb { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tn-ct { margin-left: auto; font-size: 11px; color: var(--sg-muted); }
.tree-empty { padding: 26px 0; text-align: center; color: var(--sg-muted); font-size: 12px; }
.pane-foot { border-top: 1px solid var(--sg-line); padding: 8px 12px; font-size: 11.5px; }

/* ---- 中：画布 ---- */
.canvas-pane { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; }
.cbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 14px; border-bottom: 1px solid var(--sg-line); flex-wrap: wrap; }
.cbar-l { display: flex; align-items: baseline; gap: 10px; font-size: 13px; min-width: 0; }
.cbar-l b { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 220px; }
.cbar-r { display: flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--sg-muted); flex-wrap: wrap; justify-content: flex-end; }
.lg { display: inline-flex; align-items: center; gap: 4px; }
.lg i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.lg i.sync { background: var(--sg-grad-cyan); }
.lg i.mapping { background: var(--sg-grad-amber); }
.lg i.join { background: var(--sg-grad-rose); }
.lg i.indicator { background: var(--sg-grad-accent); }
.lg i.aggregate { background: var(--sg-grad-violet); }
.vsep { width: 1px; height: 14px; background: var(--sg-line-strong); margin: 0 4px; }
.zval { width: 38px; text-align: center; font-variant-numeric: tabular-nums; }

.canvas { flex: 1; overflow: auto; min-height: 0; background-color: var(--sg-panel-2);
  background-image: radial-gradient(var(--sg-line-strong) 1px, transparent 1px); background-size: 18px 18px; }
.canvas-empty { padding: 60px 20px; text-align: center; color: var(--sg-muted); font-size: 13px; }
.flow-wrap { position: relative; }
.canvas-flow { position: absolute; left: 0; top: 0; transform-origin: 0 0; }
.edges { position: absolute; left: 0; top: 0; pointer-events: none; overflow: visible; }
.edge { fill: none; stroke: #a7b3c6; stroke-width: 1.4; }
.edge.hl { stroke: var(--sg-primary); stroke-width: 1.8; }

.fnode { position: absolute; display: flex; align-items: center; gap: 8px; padding: 0 10px; box-sizing: border-box;
  background: var(--sg-panel); border: 1px solid var(--sg-line-strong); border-radius: 10px; cursor: pointer;
  box-shadow: var(--sg-shadow); transition: border-color .15s ease, box-shadow .15s ease; }
.fnode:hover { border-color: var(--sg-primary); }
.fnode.on { border-color: var(--sg-primary); box-shadow: 0 0 0 2px var(--sg-primary-soft), var(--sg-shadow-hover); }
.chip { width: 30px; height: 22px; border-radius: 6px; display: grid; place-items: center; color: #fff; font-size: 10px; font-weight: 700; flex: none; letter-spacing: .5px; }
.chip.sync { background: var(--sg-grad-cyan); }
.chip.mapping { background: var(--sg-grad-amber); }
.chip.join { background: var(--sg-grad-rose); }
.chip.indicator { background: var(--sg-grad-accent); }
.chip.aggregate { background: var(--sg-grad-violet); }
.chip.big { width: 34px; height: 34px; font-size: 11.5px; border-radius: 8px; }
.fbody { display: flex; flex-direction: column; min-width: 0; line-height: 1.25; }
.nm { font-size: 11.5px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.nsub { font-size: 10.5px; color: var(--sg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dot { margin-left: auto; width: 18px; height: 18px; border-radius: 50%; font-size: 11px; display: grid; place-items: center; flex: none; background: var(--sg-bg-soft); color: var(--sg-muted); }
.dot.ok { background: var(--sg-accent-soft); color: var(--sg-accent); font-weight: 700; }
.dot.fail { background: rgba(229, 72, 77, .14); color: var(--el-color-danger); }
.cfoot { border-top: 1px solid var(--sg-line); padding: 7px 14px; font-size: 11.5px; }

/* ---- 右：属性 ---- */
.insp-pane { width: 280px; flex: none; border-left: 1px solid var(--sg-line); background: var(--sg-panel); overflow: auto; padding: 14px 14px 18px; min-height: 0; }
.insp-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.ih-txt { min-width: 0; }
.ih-name { font-weight: 700; font-size: 13px; word-break: break-all; }
.insp-desc { font-size: 12px; color: var(--sg-text-2); line-height: 1.5; margin-bottom: 12px; padding: 8px 10px; border-radius: 8px; background: var(--sg-panel-2); border: 1px solid var(--sg-line); }
.insp-sec { margin-bottom: 14px; }
.sec-t { font-size: 11.5px; color: var(--sg-muted); letter-spacing: .3px; margin-bottom: 6px; }
.flowline { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 11.5px; margin-bottom: 4px; }
.arrow { color: var(--sg-muted); }
.jc-meta { font-size: 11.5px; margin-top: 4px; display: flex; flex-wrap: wrap; gap: 10px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chipbtn { border: 1px solid var(--sg-line); background: var(--sg-bg-soft); color: var(--sg-text-2); border-radius: 7px; padding: 3px 8px; font-size: 11.5px; cursor: pointer; }
.chipbtn:hover { border-color: var(--sg-primary); color: var(--sg-primary); }
.insp-actions { display: flex; gap: 8px; margin-top: 6px; }
.insp-empty { padding: 24px 4px; font-size: 12.5px; }
</style>
