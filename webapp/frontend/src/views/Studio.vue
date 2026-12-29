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
      <div class="tree-wrap" @contextmenu.prevent="openMenu($event, 'treeblank', '')">
        <el-tree ref="treeRef" :data="treeData" node-key="id" :props="{ label: 'label', children: 'children' }"
                 default-expand-all highlight-current :expand-on-click-node="false" @node-click="onNodeClick"
                 @node-contextmenu="onTreeMenu">
          <template #default="{ data }">
            <span class="tn">
              <span class="tn-ic" :class="data.kind">
                <el-icon v-if="data.kind === 'job'" :size="11"><SetUp /></el-icon>
                <el-icon v-else-if="data.kind === 'table'" :size="11"><Grid /></el-icon>
                <el-icon v-else :size="12"><Files /></el-icon>
              </span>
              <span class="tn-lb">{{ data.label }}</span>
              <span v-if="data.custom" class="tn-ct">自建</span>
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
          <b :title="activeFlowLabel" @contextmenu.prevent="activeFlow && openMenu($event, 'flow', activeFlow)">{{ activeFlowLabel || '全部作业' }}</b>
          <span class="muted">{{ activeRoot ? '源表 ' + activeRoot + ' · ' : '' }}{{ laid.length }} 个作业 · 血缘来自当前用户作业目录</span>
        </div>
        <div class="cbar-r">
          <el-button size="small" type="primary" :loading="flowRunning"
                     :disabled="!auth.canOperate || flowRunning || !laid.length"
                     @click="runFlow">运行整个工作流</el-button>
          <span class="vsep" />
          <span v-for="lg in legend" :key="lg.k" class="lg"><i :class="lg.k" />{{ lg.t }}</span>
          <span class="vsep" />
          <el-button text size="small" @click="zoomBy(-0.1)">−</el-button>
          <span class="zval">{{ Math.round(zoom * 100) }}%</span>
          <el-button text size="small" @click="zoomBy(0.1)">＋</el-button>
          <el-button size="small" @click="fitView">适应</el-button>
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>

      <div ref="vp" class="canvas" @contextmenu.prevent="openMenu($event, 'canvas', '')">
        <div v-if="!laid.length && !loading" class="canvas-empty">当前工作流没有作业 —— 右键作业 →「加入工作流」，或在左侧「工作流」空白处右键新建。</div>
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
                 @click="selectNode(n.id)"
                 @pointerdown="startDrag($event, n)"
                 @contextmenu.prevent.stop="openMenu($event, 'node', n.id)">
              <span class="chip" :class="n.type">{{ n.badge }}</span>
              <span class="fbody">
                <span class="nm" :title="n.id">{{ n.label }}</span>
                <span class="nsub mono">{{ n.id }} · {{ n.target }}</span>
              </span>
              <span class="dot" :class="n.state" :title="n.tip">{{ n.state === 'ok' ? '✓' : n.state === 'running' ? '…' : '·' }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="cfoot muted">每个方块是一个作业（用户作业目录）；连线 = 上游作业的目标表被下游作业当作源表；点方块看右侧属性 · 可拖动方块调位置（会记住）· 右键方块 / 空白处有更多操作</div>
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
            <span v-if="cur.nextRun">下次运行 {{ cur.nextRun }}</span>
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

        <div class="insp-sec">
          <div class="sec-t">操作</div>
          <div class="insp-actions">
            <el-button size="small" :disabled="!auth.canOperate || !!busy[cur.id] || flowRunning || !canRun(cur.type)"
                       :loading="busy[cur.id] === 'preflight'" @click="preflight(cur.id)">预检</el-button>
            <el-button size="small" type="primary" :disabled="!auth.canOperate || !!busy[cur.id] || flowRunning || !canRun(cur.type)"
                       :loading="busy[cur.id] === 'run'" @click="runOne(cur.id)">运行</el-button>
            <el-button size="small" :disabled="!auth.canOperate || !!busy[cur.id] || flowRunning || !canInit(cur.type)"
                       :loading="busy[cur.id] === 'init'" @click="initJob(cur.id)">初始化</el-button>
          </div>
          <div v-if="!canRun(cur.type)" class="jc-meta muted">这类作业不在工作台执行：映射去「字段映射」页、指标去「指标开发」页</div>
          <div class="insp-actions">
            <el-button size="small" @click="router.push('/jobs')">去「作业」页</el-button>
            <el-button size="small" @click="router.push({ path: '/runs', query: { job: cur.id } })">运行记录</el-button>
          </div>
          <div v-if="pfJob === cur.id && pfChecks.length" class="pf-list">
            <div v-for="(c, i) in pfChecks" :key="i" class="pf-row" :class="String(c.level || '').toLowerCase()">
              <span class="pf-lv">{{ c.level }}</span><span class="pf-msg">{{ c.code }} {{ c.message }}</span>
            </div>
          </div>
        </div>
      </template>
      <div v-else class="insp-empty muted">在左侧或画布上选一个作业，查看它的属性、上下游与最近运行。</div>
    </aside>

    <!-- 右键菜单 -->
    <div v-if="menu.open" class="ctx-mask" @click="closeMenu" @contextmenu.prevent="closeMenu" />
    <div v-if="menu.open" class="ctx-menu" :style="{ left: menu.x + 'px', top: menu.y + 'px' }">
      <template v-if="menu.kind === 'node'">
        <button class="ctx-item" :disabled="!canRun(jobType(menu.id)) || flowRunning" @click="ctxAct('preflight')">预检</button>
        <button class="ctx-item" :disabled="!canRun(jobType(menu.id)) || flowRunning" @click="ctxAct('run')">运行这个作业</button>
        <button class="ctx-item" :disabled="!canInit(jobType(menu.id)) || flowRunning" @click="ctxAct('init')">初始化表结构</button>
        <div class="ctx-sep" />
        <button class="ctx-item" @click="ctxAct('runs')">查看运行记录</button>
        <button class="ctx-item" @click="ctxAct('jobs')">去「作业」页</button>
        <button class="ctx-item" @click="ctxAct('schedule')">作业调度</button>
        <div class="ctx-sep" />
        <button class="ctx-item" @click="ctxAct('copyId')">复制作业名</button>
        <button class="ctx-item" @click="ctxAct('focusFlow')">只看它所属的工作流</button>
        <button class="ctx-item" @click="ctxAct('renameFlow')">重命名工作流…</button>
        <button class="ctx-item" @click="ctxAct('resetPos')">恢复它的自动位置</button>
        <template v-if="customFlows.length">
          <div class="ctx-sep" />
          <button class="ctx-item" v-for="cf in customFlows" :key="cf.id"
                  :disabled="cf.jobs.includes(menu.id)" @click="ctxAct('addToFlow', cf.id)">
            加入工作流「{{ cf.name }}」{{ cf.jobs.includes(menu.id) ? '（已加入）' : '' }}
          </button>
          <button class="ctx-item" v-if="activeFlowIsCustom && activeFlowHasJob(menu.id)"
                  @click="ctxAct('removeFromFlow')">从「{{ activeFlowLabel }}」移除</button>
        </template>
      </template>
      <template v-else-if="menu.kind === 'flow'">
        <button class="ctx-item" @click="ctxAct('renameFlow')">重命名工作流…</button>
        <button class="ctx-item" :disabled="flowRunning" @click="ctxAct('runFlow')">运行整个工作流</button>
        <button class="ctx-item" @click="ctxAct('openFlow')">只看这个工作流</button>
        <button class="ctx-item" @click="ctxAct('copyFlowName')">复制工作流名</button>
        <div class="ctx-sep" />
        <button class="ctx-item" @click="ctxAct('resetFlowPos')">本工作流节点恢复自动布局</button>
        <button class="ctx-item" v-if="isCustomFlow(menu.id)" @click="ctxAct('deleteFlow')">删除这个工作流</button>
      </template>
      <template v-else-if="menu.kind === 'treeblank'">
        <button class="ctx-item" @click="ctxAct('newFlow')">新建工作流…</button>
        <button class="ctx-item" @click="ctxAct('refresh')">刷新</button>
      </template>
      <template v-else>
        <button class="ctx-item" @click="ctxAct('newFlow')">新建工作流…</button>
        <button class="ctx-item" v-if="activeFlow" @click="ctxAct('renameFlow')">重命名当前工作流…</button>
        <button class="ctx-item" :disabled="flowRunning" @click="ctxAct('runFlow')">运行整个工作流</button>
        <button class="ctx-item" @click="ctxAct('fit')">适应画布</button>
        <button class="ctx-item" @click="ctxAct('resetFlowPos')">重置本工作流节点位置</button>
        <button class="ctx-item" @click="ctxAct('refresh')">刷新</button>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Files, Grid, Search, SetUp } from '@element-plus/icons-vue'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'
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
const auth = useAuth()
const busy = ref<Record<string, string>>({})
const pfJob = ref('')
const pfChecks = ref<any[]>([])
const flowRunning = ref(false)
const runState = ref<Record<string, string>>({})
const flowNames = ref<Record<string, string>>({})
const dragPos = ref<Record<string, { x: number; y: number }>>({})
const customFlows = ref<{ id: string; name: string; jobs: string[] }[]>([])
const menu = ref<{ open: boolean; x: number; y: number; kind: 'node' | 'flow' | 'canvas' | 'treeblank'; id: string }>(
  { open: false, x: 0, y: 0, kind: 'canvas', id: '' })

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
  const auto = Object.values(groups).map(js => {
    const srcSet = new Set<string>(); const tgtSet = new Set<string>()
    for (const e of edges.value) if (js.includes(e.name)) { srcSet.add(e.from); tgtSet.add(e.to) }
    const roots = [...srcSet].filter(t => !tgtSet.has(t)).sort()
    const key = roots.join('+') || [...srcSet][0] || js[0]
    const label = roots.length ? roots.map(r => FLOW_ALIAS[r] || r).join(' + ')
      : (FLOW_ALIAS[key] || key)
    return { id: 'wf:' + key, label, root: roots.join(', ') || key, jobs: js.slice().sort(), custom: false }
  })
  // 自建工作流（左侧「工作流」空白处右键 → 新建）：排前面，空着也保留
  const custom = customFlows.value.map(cf => ({
    id: cf.id, label: cf.name, root: '', jobs: cf.jobs.slice().sort(), custom: true,
  }))
  return [...custom, ...auto].sort((a, b) =>
    Number(b.custom) - Number(a.custom) || b.jobs.length - a.jobs.length || a.label.localeCompare(b.label))
})
const flowCount = computed(() => workflows.value.length)

function flowLabel(w: { id: string; label: string }): string {
  return flowNames.value[w.id] || w.label
}

const activeFlowObj = computed(() => workflows.value.find(w => w.id === activeFlow.value) || null)
const activeFlowLabel = computed(() => (activeFlowObj.value ? flowLabel(activeFlowObj.value) : ''))

const activeJobs = computed(() => {
  const wf = activeFlowObj.value
  return wf ? wf.jobs : Object.keys(jobMeta.value)
})

const activeRoot = computed(() => activeFlowObj.value?.root || '')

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
  let flowW = Math.max(420, maxCols * NODE_W + (maxCols - 1) * HGAP + PADX * 2)
  let flowH = Math.max(300, rows * NODE_H + (rows - 1) * VGAP + PADY * 2)

  const pos: Record<string, { x: number; y: number }> = {}
  for (const r of rks) {
    const row = byRank[r]
    const rowW = row.length * NODE_W + (row.length - 1) * HGAP
    const x0 = (flowW - rowW) / 2
    row.forEach((n, i) => { pos[n] = { x: x0 + i * (NODE_W + HGAP), y: PADY + r * (NODE_H + VGAP) } })
  }
  // 手动拖过的位置优先（画布也要跟着撑大，别让方块跑出边界）
  for (const n of list) {
    const o = dragPos.value[n]
    if (!o) continue
    pos[n] = { x: o.x, y: o.y }
    flowW = Math.max(flowW, o.x + NODE_W + PADX)
    flowH = Math.max(flowH, o.y + NODE_H + PADY)
  }

  const nodes = list.map(n => {
    const meta = jobMeta.value[n]
    const st = statusByJob.value[n] || ''
    const rs = runState.value[n] || ''
    return {
      id: n, x: pos[n]?.x ?? 0, y: pos[n]?.y ?? 0, rank: rank[n] ?? 0,
      type: meta?.type || 'sync', badge: TYPE_BADGE[meta?.type || 'sync'] || '同步',
      label: jobLabel(n),
      target: (meta?.tgt || []).join(', ') || '—',
      state: rs === 'running' ? 'running' : (rs || (st === 'committed' ? 'ok' : (st ? 'fail' : 'none'))),
      tip: rs === 'running' ? '正在运行…' : (st ? `最近运行：${st}` : '没有运行记录')
    }
  })

  const paths = deps.map(d => {
    const a = pos[d.from]; const b = pos[d.to]
    if (!a || !b) return null
    const x1 = a.x + NODE_W / 2; const y1 = a.y + NODE_H
    const x2 = b.x + NODE_W / 2; const y2 = b.y
    // 树枝状：从父节点底部到子节点顶部的平滑分支曲线
    const mid = (y1 + y2) / 2
    const dstr = `M ${x1} ${y1} C ${x1} ${mid}, ${x2} ${mid}, ${x2} ${y2}`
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
    nextRun: schedMap.value[id] || '',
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
    const searching = !!q.value.trim()
    for (const w of workflows.value) {
      const fl = flowLabel(w)
      const jb = hit(fl) ? w.jobs : w.jobs.filter(hit)
      if (!jb.length && (searching || !w.custom)) continue    // 自建工作流空着也列出来（方便右键加作业）
      out.push({ id: w.id, label: fl, kind: w.custom ? 'customflow' : 'flow',
        custom: w.custom, count: w.custom ? w.jobs.length : jb.length,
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
  if (data.kind === 'flow' || data.kind === 'customflow') {
    activeFlow.value = data.id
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
  const wf = workflows.value.find(w => !w.custom && w.jobs.includes(id))
    || workflows.value.find(w => w.jobs.includes(id))
  if (wf && wf.id !== activeFlow.value) {
    activeFlow.value = wf.id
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
    const [l, li, j, r, s, st] = await Promise.all([
      api<any>('/layers'),
      api<any>('/metadata/lineage'),
      api<any>('/jobs'),
      api<any>('/runs?limit=50'),
      api<any>('/schedules').catch(() => ({ jobs: [] })),
      api<any>('/studio').catch(() => ({ flows: {}, positions: {} }))
    ])
    flowNames.value = (st && st.flows) || {}
    dragPos.value = (st && st.positions) || {}
    customFlows.value = (st && st.customFlows) || []
    layers.value = l.layers || []
    edges.value = li.edges || []
    jobs.value = j.items || []
    runs.value = r.items || []
    const sm: Record<string, string> = {}
    for (const x of s.jobs || []) {
      const nm = x.name || x.id
      if (nm && x.schedule && x.schedule.next_run_at) sm[nm] = String(x.schedule.next_run_at).slice(0, 16)
    }
    schedMap.value = sm

    if (!activeFlow.value || !workflows.value.some(w => w.id === activeFlow.value)) {
      activeFlow.value = workflows.value[0]?.id || ''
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

function isCustomFlow(id: string): boolean {
  return customFlows.value.some(cf => cf.id === id)
}

const activeFlowIsCustom = computed(() => isCustomFlow(activeFlow.value))

function activeFlowHasJob(id: string): boolean {
  return !!customFlows.value.find(cf => cf.id === activeFlow.value)?.jobs.includes(id)
}

async function saveCustomFlows() {
  if (!auth.canOperate) return
  try {
    const r = await api<any>('/studio', { method: 'PUT', json: { customFlows: customFlows.value } })
    customFlows.value = (r && r.customFlows) || []
  } catch (e: any) {
    ElMessage.error(e?.message || '保存工作流失败')
  }
}

async function createFlow() {
  if (!auth.canOperate) { ElMessage.warning('只读账号不能新建工作流'); return }
  let name = ''
  try {
    const r: any = await ElMessageBox.prompt('工作流名字', '新建工作流', {
      inputValue: '', confirmButtonText: '创建', cancelButtonText: '取消',
      inputValidator: (v: string) => !!String(v || '').trim() || '名字不能为空',
    })
    name = String(r?.value || '').trim().slice(0, 60)
  } catch { return }
  if (!name) return
  const id = 'wf:custom:' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
  customFlows.value = [...customFlows.value, { id, name, jobs: [] }]
  await saveCustomFlows()
  activeFlow.value = id
  nextTick(fitView)
  ElMessage.success(`已新建工作流「${name}」：右键作业 →「加入工作流」把它加进来`)
}

async function addToFlow(flowId: string, jobId: string) {
  const cf = customFlows.value.find(x => x.id === flowId)
  if (!cf || cf.jobs.includes(jobId)) return
  customFlows.value = customFlows.value.map(x => x.id === flowId ? { ...x, jobs: [...x.jobs, jobId] } : x)
  await saveCustomFlows()
  ElMessage.success(`已把 ${jobLabel(jobId)} 加入「${cf.name}」`)
}

async function removeFromFlow(flowId: string, jobId: string) {
  customFlows.value = customFlows.value.map(x => x.id === flowId
    ? { ...x, jobs: x.jobs.filter(j => j !== jobId) } : x)
  await saveCustomFlows()
  ElMessage.success('已从工作流移除（作业本身还在）')
}

async function deleteFlow(flowId: string) {
  const cf = customFlows.value.find(x => x.id === flowId)
  if (!cf) return
  try {
    await ElMessageBox.confirm(`删除自建工作流「${cf.name}」？（只删这个分组，不删作业）`, '删除工作流', { type: 'warning' })
  } catch { return }
  customFlows.value = customFlows.value.filter(x => x.id !== flowId)
  await saveCustomFlows()
  if (activeFlow.value === flowId) activeFlow.value = workflows.value[0]?.id || ''
  ElMessage.success(`已删除工作流「${cf.name}」`)
}

function jobType(id: string): string {
  return jobMeta.value[id]?.type || 'sync'
}

// ---------------- 右键菜单 ----------------
function openMenu(ev: MouseEvent | Event, kind: 'node' | 'flow' | 'canvas' | 'treeblank', id: string) {
  const e = ev as MouseEvent
  if (kind === 'node' && id) selectNode(id)
  const x = Math.min(e.clientX, window.innerWidth - 220)
  const y = Math.min(e.clientY, window.innerHeight - 280)
  menu.value = { open: true, x: Math.max(4, x), y: Math.max(4, y), kind, id }
}

function closeMenu() {
  if (menu.value.open) menu.value = { ...menu.value, open: false }
}

function onTreeMenu(ev: any, data: any) {
  ev.preventDefault()
  ev.stopPropagation()                       // 不然会冒泡到 tree-wrap 的「空白处」菜单
  if (data?.kind === 'flow' || data?.kind === 'customflow') openMenu(ev, 'flow', String(data.id || ''))
  else if (data?.kind === 'job') openMenu(ev, 'node', String(data.id || '').replace(/^j:/, ''))
}

function flowIdOf(kind: string, id: string): string {
  if (kind === 'flow') return id
  if (kind === 'canvas') return activeFlow.value      // 空白画布右键：改的是当前这个工作流
  const wf = workflows.value.find(w => w.jobs.includes(id))
  return wf ? wf.id : ''
}

async function ctxAct(action: string, arg?: string) {
  const { kind, id } = menu.value
  closeMenu()
  const flowId = flowIdOf(kind, id)
  if (action === 'preflight') await preflight(id)
  else if (action === 'run') await runOne(id)
  else if (action === 'init') await initJob(id)
  else if (action === 'runs') router.push({ path: '/runs', query: { job: id } })
  else if (action === 'jobs') router.push('/jobs')
  else if (action === 'schedule') router.push('/schedule')
  else if (action === 'copyId') await copyText(id)
  else if (action === 'focusFlow') focusJob(id)
  else if (action === 'renameFlow') await renameFlow(flowId)
  else if (action === 'openFlow') { if (id) { activeFlow.value = id; nextTick(fitView) } }
  else if (action === 'copyFlowName') await copyText(flowLabel(workflows.value.find(w => w.id === id) || { id, label: id }))
  else if (action === 'runFlow') await runFlow()
  else if (action === 'fit') fitView()
  else if (action === 'resetFlowPos') await resetFlowPositions()
  else if (action === 'resetPos') await resetOnePosition(id)
  else if (action === 'refresh') await load()
  else if (action === 'newFlow') await createFlow()
  else if (action === 'addToFlow') await addToFlow(arg || '', id)
  else if (action === 'removeFromFlow') await removeFromFlow(activeFlow.value, id)
  else if (action === 'deleteFlow') await deleteFlow(id)
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success(`已复制：${text}`)
  } catch {
    ElMessage.warning('复制失败（浏览器不允许剪贴板）')
  }
}

// ---------------- 工作流改名 / 节点位置（存 SYNCGUARD_HOME/studio.json） ----------------
async function saveStudio(payload: { flows?: Record<string, string>; positions?: Record<string, { x: number; y: number } | null> }) {
  if (!auth.canOperate) return
  try {
    const r = await api<any>('/studio', { method: 'PUT', json: payload })
    flowNames.value = (r && r.flows) || {}
    dragPos.value = (r && r.positions) || {}
  } catch (e: any) {
    ElMessage.error(e?.message || '保存工作台布局失败')
  }
}

async function renameFlow(flowId: string) {
  const w = workflows.value.find(x => x.id === flowId)
  if (!w) return
  if (!auth.canOperate) { ElMessage.warning('只读账号不能改名'); return }
  let name = ''
  try {
    const r: any = await ElMessageBox.prompt(w.custom ? '新的工作流名字' : '新的工作流名字（留空 = 恢复默认名字）', '重命名工作流', {
      inputValue: flowLabel(w), confirmButtonText: '保存', cancelButtonText: '取消',
      inputValidator: (v: string) => String(v || '').trim().length <= 60 || '最多 60 个字',
    })
    name = String(r?.value || '').trim()
  } catch { return }
  if (w.custom) {                             // 自建工作流：改 customFlows 里的 name（不能为空）
    if (!name) { ElMessage.warning('自建工作流的名字不能为空'); return }
    customFlows.value = customFlows.value.map(cf => cf.id === flowId ? { ...cf, name } : cf)
    await saveCustomFlows()
    ElMessage.success(`工作流已改名：${name}`)
    return
  }
  await saveStudio({ flows: { [flowId]: name } })
  ElMessage.success(name ? `工作流已改名：${name}` : '已恢复默认名字')
}

async function resetFlowPositions() {
  const positions: Record<string, null> = {}
  for (const j of activeJobs.value) positions[j] = null
  const m = { ...dragPos.value }
  for (const j of activeJobs.value) delete m[j]
  dragPos.value = m
  await saveStudio({ positions: positions as any })
  ElMessage.success('本工作流节点已恢复自动布局')
}

async function resetOnePosition(id: string) {
  const m = { ...dragPos.value }
  delete m[id]
  dragPos.value = m
  await saveStudio({ positions: { [id]: null } as any })
}

// ---------------- 节点拖动（松开后存到 studio.json） ----------------
let dragCtx: { id: string; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null = null

function startDrag(ev: any, n: any) {
  if (ev.button !== 0) return
  dragCtx = { id: n.id, sx: ev.clientX, sy: ev.clientY, ox: n.x, oy: n.y, moved: false }
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', onDragEnd, { once: true })
}

function onDragMove(ev: PointerEvent) {
  if (!dragCtx) return
  const dx = (ev.clientX - dragCtx.sx) / zoom.value
  const dy = (ev.clientY - dragCtx.sy) / zoom.value
  if (!dragCtx.moved && Math.abs(dx) + Math.abs(dy) < 3) return
  dragCtx.moved = true
  dragPos.value = { ...dragPos.value, [dragCtx.id]: {
    x: Math.max(0, Math.round(dragCtx.ox + dx)),
    y: Math.max(0, Math.round(dragCtx.oy + dy)),
  } }
}

function onDragEnd() {
  window.removeEventListener('pointermove', onDragMove)
  const d = dragCtx
  dragCtx = null
  if (!d || !d.moved) return
  const p = dragPos.value[d.id]
  if (p) void saveStudio({ positions: { [d.id]: p } })
}

function canRun(t: string): boolean {
  return t === 'sync' || t === 'aggregate' || t === 'join'
}

function canInit(t: string): boolean {
  return t === 'sync'      // 初始化表结构只支持同步作业（聚合/融合是 DROP+CREATE 自己建）
}

function setBusy(id: string, what: string) {
  const m = { ...busy.value }
  if (what) m[id] = what
  else delete m[id]
  busy.value = m
}

async function preflight(id: string) {
  setBusy(id, 'preflight')
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(id)}/preflight`, { method: 'POST', json: {} })
    pfJob.value = id
    pfChecks.value = Array.isArray(r?.checks) ? r.checks : []
    if (r?.passed) ElMessage.success(`${jobLabel(id)}：预检通过`)
    else ElMessage.warning(`${jobLabel(id)}：预检未通过，看右侧结果`)
  } catch (e: any) {
    ElMessage.error(e?.message || '预检失败')
  } finally {
    setBusy(id, '')
  }
}

async function initJob(id: string) {
  setBusy(id, 'init')
  try {
    await api(`/jobs/${encodeURIComponent(id)}/init`, { method: 'POST', json: {} })
    ElMessage.success(`${jobLabel(id)}：表结构已初始化`)
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '初始化失败')
  } finally {
    setBusy(id, '')
  }
}

async function waitTask(taskId: string, timeoutMs = 10 * 60 * 1000): Promise<boolean> {
  const t0 = Date.now()
  for (;;) {
    const r = await api<any>(`/tasks/${encodeURIComponent(taskId)}`)
    const st = r?.task?.status
    if (st === 'done') return true
    if (st === 'failed') return false
    if (Date.now() - t0 > timeoutMs) throw new Error('等待任务超时（可到「任务队列」看日志）')
    await new Promise((res) => setTimeout(res, 1200))
  }
}

async function runOne(id: string) {
  setBusy(id, 'run')
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(id)}/run-async`, { method: 'POST', json: {} })
    const tid = String(r?.task_id || '')
    if (!tid) throw new Error('后端未返回任务 ID')
    const ok = await waitTask(tid)
    if (ok) ElMessage.success(`${jobLabel(id)}：运行完成`)
    else ElMessage.error(`${jobLabel(id)}：运行失败（到「任务队列」看日志）`)
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '运行失败')
  } finally {
    setBusy(id, '')
  }
}

function topoOrder(list: string[]): string[] {
  const inList = new Set(list)
  const deps = jobDeps.value.filter((d) => inList.has(d.from) && inList.has(d.to))
  const indeg: Record<string, number> = {}
  const adj: Record<string, string[]> = {}
  for (const n of list) { indeg[n] = 0; adj[n] = [] }
  for (const d of deps) { adj[d.from].push(d.to); indeg[d.to] += 1 }
  const q = list.filter((n) => indeg[n] === 0)
  const out: string[] = []
  while (q.length) {
    const u = q.shift() as string
    out.push(u)
    for (const v of adj[u]) { indeg[v] -= 1; if (indeg[v] === 0) q.push(v) }
  }
  for (const n of list) if (!out.includes(n)) out.push(n)   // 有环就按原序补上
  return out
}

async function runFlow() {
  if (!auth.canOperate || flowRunning.value) return
  const order = topoOrder(activeJobs.value.slice())
    .filter((id) => canRun(jobMeta.value[id]?.type || 'sync'))
  if (!order.length) {
    ElMessage.warning('当前工作流里没有可执行的作业（同步 / 聚合 / 融合）')
    return
  }
  try {
    await ElMessageBox.confirm(
      `按依赖顺序运行「${activeFlowLabel.value || '全部作业'}」的 ${order.length} 个作业？`,
      '运行工作流', { type: 'warning' })
  } catch { return }
  flowRunning.value = true
  runState.value = {}
  let failed = ''
  try {
    for (const id of order) {
      runState.value = { ...runState.value, [id]: 'running' }
      try {
        const r = await api<any>(`/jobs/${encodeURIComponent(id)}/run-async`, { method: 'POST', json: {} })
        const tid = String(r?.task_id || '')
        if (!tid) throw new Error('后端未返回任务 ID')
        const ok = await waitTask(tid)
        runState.value = { ...runState.value, [id]: ok ? 'ok' : 'fail' }
        if (!ok) { failed = id; break }
      } catch (e: any) {
        runState.value = { ...runState.value, [id]: 'fail' }
        ElMessage.error(`${jobLabel(id)}：${e?.message || '提交失败'}`)
        failed = id
        break
      }
    }
    if (failed) ElMessage.warning(`工作流在「${jobLabel(failed)}」停下（失败），后面的作业没有执行`)
    else ElMessage.success(`工作流 ${order.length} 个作业全部运行完成`)
  } finally {
    flowRunning.value = false
    await load()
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
.tn-ic.customflow { background: var(--sg-grad-amber); }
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
.dot.running { background: var(--sg-primary-soft); color: var(--sg-primary); font-weight: 700; }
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
.insp-actions { display: flex; gap: 8px; margin-top: 6px; flex-wrap: wrap; }
.pf-list { margin-top: 8px; max-height: 170px; overflow: auto; border: 1px solid var(--sg-line); border-radius: 8px; padding: 6px 8px; background: var(--sg-panel-2); }
.pf-row { display: flex; gap: 6px; font-size: 11.5px; line-height: 1.5; }
.pf-lv { flex: none; width: 34px; font-weight: 700; }
.pf-row.fail .pf-lv { color: var(--el-color-danger); }
.pf-row.warn .pf-lv { color: var(--el-color-warning); }
.pf-row.pass .pf-lv, .pf-row.info .pf-lv { color: var(--sg-accent); }
.insp-empty { padding: 24px 4px; font-size: 12.5px; }

/* ---- 右键菜单 ---- */
.ctx-mask { position: fixed; inset: 0; z-index: 2990; }
.ctx-menu { position: fixed; z-index: 3000; min-width: 190px; padding: 6px; border-radius: 10px;
  background: var(--sg-panel); border: 1px solid var(--sg-line-strong); box-shadow: var(--sg-shadow-hover); }
.ctx-item { display: block; width: 100%; text-align: left; border: none; background: transparent;
  padding: 6px 10px; border-radius: 6px; font-size: 12.5px; color: var(--sg-text-2); cursor: pointer; }
.ctx-item:hover:not(:disabled) { background: var(--sg-primary-soft); color: var(--sg-primary); }
.ctx-item:disabled { opacity: .45; cursor: not-allowed; }
.ctx-sep { height: 1px; background: var(--sg-line); margin: 4px 6px; }
.fnode { user-select: none; }
</style>
