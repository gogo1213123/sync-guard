<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>总览</h2>
        <div class="desc">连接、作业与最近批次的当前状态</div>
      </div>
      <div class="head-actions">
        <el-button @click="router.push('/guide')">使用指南</el-button>
        <el-button :loading="loading" @click="load">
          <el-icon style="margin-right: 6px"><Refresh /></el-icon>刷新
        </el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card c-blue">
        <div class="stat-top">
          <span class="stat-icon"><el-icon :size="19"><Connection /></el-icon></span>
          <span class="stat-label">连接数</span>
        </div>
        <div class="stat-value">{{ stats.connections }}</div>
        <div class="stat-sub">conn list</div>
      </div>
      <div class="stat-card c-teal">
        <div class="stat-top">
          <span class="stat-icon"><el-icon :size="19"><Tickets /></el-icon></span>
          <span class="stat-label">作业数</span>
        </div>
        <div class="stat-value">{{ stats.jobs }}</div>
        <div class="stat-sub">jobs/*.yaml</div>
      </div>
      <div class="stat-card c-violet">
        <div class="stat-top">
          <span class="stat-icon"><el-icon :size="19"><Clock /></el-icon></span>
          <span class="stat-label">最近批次</span>
        </div>
        <div class="stat-value sm mono">{{ stats.lastBatch || '—' }}</div>
        <div class="stat-sub">{{ stats.lastStatus || '还没有批次' }}</div>
      </div>
      <div class="stat-card c-amber">
        <div class="stat-top">
          <span class="stat-icon"><el-icon :size="19"><TrendCharts /></el-icon></span>
          <span class="stat-label">最近写入行数</span>
        </div>
        <div class="stat-value">{{ stats.lastRows }}</div>
        <div class="stat-sub">{{ stats.lastRps ? stats.lastRps + ' 行/秒' : '—' }}</div>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom:14px" />

    <div class="quick-grid">
      <router-link v-for="q in quick" :key="q.to" :to="q.to" class="quick-item">
        <span class="quick-icon" :class="q.tone"><el-icon :size="18"><component :is="q.icon" /></el-icon></span>
        <span class="quick-text">
          <b>{{ q.label }}</b>
          <span>{{ q.desc }}</span>
        </span>
        <el-icon class="quick-arrow" :size="14"><ArrowRight /></el-icon>
      </router-link>
    </div>

    <el-card shadow="never">
      <template #header>
        <div class="card-head">
          <b>最近批次</b>
          <span class="muted">最近 8 条</span>
        </div>
      </template>
      <el-table v-if="runs.length" :data="runs" size="small">
        <el-table-column prop="batch_id" label="批次号" min-width="200"><template #default="{ row }"><span class="mono">{{ row.batch_id }}</span></template></el-table-column>
        <el-table-column prop="job" label="作业" min-width="140" />
        <el-table-column prop="status" label="状态" width="110"><template #default="{ row }"><el-tag size="small" :type="row.status === 'committed' ? 'success' : 'info'">{{ row.status }}</el-tag></template></el-table-column>
        <el-table-column prop="rows_written" label="行数" width="100" />
        <el-table-column label="耗时" width="100"><template #default="{ row }">{{ row.wall_seconds ?? '—' }}s</template></el-table-column>
        <el-table-column prop="started_at" label="开始时间" min-width="170" />
      </el-table>
      <div v-else class="empty-tip">
        还没有批次记录。先到「作业」页运行一次同步。
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight, CircleCheck, Clock, Connection, List, Refresh, Search, Tickets, Timer, TrendCharts
} from '@element-plus/icons-vue'
import { api } from '@/api'

const router = useRouter()
const loading = ref(false)
const warning = ref('')
const runs = ref<any[]>([])
const stats = reactive({ connections: 0, jobs: 0, lastBatch: '', lastStatus: '', lastRows: 0, lastRps: 0 })

const quick = [
  { to: '/jobs', label: '运行作业', desc: '预检 / 立即执行', icon: Tickets, tone: 'blue' },
  { to: '/runs', label: '运行记录', desc: '批次 / 分片 / 对账', icon: List, tone: 'teal' },
  { to: '/quality', label: '数据质量', desc: '规则校验 + 接口校验', icon: CircleCheck, tone: 'violet' },
  { to: '/indicators', label: '指标开发', desc: '规则表 → 指标三件套', icon: TrendCharts, tone: 'amber' },
  { to: '/schedule', label: '作业调度', desc: 'cron 定时任务', icon: Timer, tone: 'cyan' },
  { to: '/query', label: '数据查询', desc: '只读白名单可视化查询', icon: Search, tone: 'rose' }
]

async function load() {
  loading.value = true
  try {
    const [c, j, r] = await Promise.all([
      api<any>('/connections'),
      api<any>('/jobs'),
      api<any>('/runs?limit=8')
    ])
    stats.connections = (c.items || []).length
    stats.jobs = (j.items || []).length
    runs.value = r.items || []
    warning.value = r.warning || ''
    if (runs.value.length) {
      const b = runs.value[0]
      stats.lastBatch = b.batch_id
      stats.lastStatus = b.status
      stats.lastRows = b.rows_written || 0
      stats.lastRps = b.rows_per_sec || 0
    }
  } catch (e: any) {
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin-bottom: 18px; }
.stat-card {
  position: relative; overflow: hidden;
  padding: 14px 18px 15px;
  border: 1px solid var(--sg-line); border-radius: var(--sg-radius);
  background: var(--sg-panel); box-shadow: var(--sg-shadow);
  transition: transform .18s ease, box-shadow .18s ease;
}
.stat-card:hover { transform: translateY(-2px); box-shadow: var(--sg-shadow-hover); }
.stat-card::before { content: ''; position: absolute; left: 0; top: 0; bottom: 0; width: 4px; }
.stat-card::after { content: ''; position: absolute; right: -46px; bottom: -64px; width: 140px; height: 140px; border-radius: 50%; opacity: .10; }
.c-blue::before, .c-blue .stat-icon { background: var(--sg-grad-primary); }
.c-teal::before, .c-teal .stat-icon { background: var(--sg-grad-accent); }
.c-violet::before, .c-violet .stat-icon { background: var(--sg-grad-violet); }
.c-amber::before, .c-amber .stat-icon { background: var(--sg-grad-amber); }
.c-blue::after { background: #3b6ef6; }
.c-teal::after { background: #12b886; }
.c-violet::after { background: #7c5cff; }
.c-amber::after { background: #f39c1a; }
.stat-top { display: flex; align-items: center; gap: 10px; }
.stat-icon {
  width: 34px; height: 34px; border-radius: 10px; flex: none;
  display: grid; place-items: center; color: #fff;
  box-shadow: 0 4px 12px rgba(30, 60, 120, .18);
}
.stat-label { color: var(--sg-muted); font-size: 12px; letter-spacing: .3px; }
.stat-value { font-size: 26px; font-weight: 700; margin: 8px 0 1px; line-height: 1.2; font-variant-numeric: tabular-nums; }
.stat-value.sm { font-size: 15px; line-height: 1.9; word-break: break-all; }
.stat-sub { color: var(--sg-muted); font-size: 12px; }

.quick-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; margin-bottom: 18px; }
.quick-item {
  display: flex; align-items: center; gap: 12px; padding: 11px 14px;
  border: 1px solid var(--sg-line); border-radius: 12px; background: var(--sg-panel);
  box-shadow: var(--sg-shadow); text-decoration: none; color: var(--sg-text);
  transition: transform .16s ease, box-shadow .16s ease, border-color .16s ease;
}
.quick-item:hover { transform: translateY(-2px); box-shadow: var(--sg-shadow-hover); border-color: var(--sg-line-strong); }
.quick-icon { width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; color: #fff; flex: none; }
.quick-icon.blue { background: var(--sg-grad-primary); }
.quick-icon.teal { background: var(--sg-grad-accent); }
.quick-icon.violet { background: var(--sg-grad-violet); }
.quick-icon.amber { background: var(--sg-grad-amber); }
.quick-icon.cyan { background: var(--sg-grad-cyan); }
.quick-icon.rose { background: var(--sg-grad-rose); }
.quick-text { display: flex; flex-direction: column; line-height: 1.35; min-width: 0; }
.quick-text b { font-size: 13.5px; font-weight: 600; }
.quick-text span { font-size: 12px; color: var(--sg-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.quick-arrow { margin-left: auto; color: var(--sg-muted); opacity: .55; flex: none; transition: transform .16s ease, opacity .16s ease; }
.quick-item:hover .quick-arrow { opacity: 1; color: var(--sg-primary); transform: translateX(2px); }
.card-head { display: flex; align-items: center; gap: 12px; }
</style>
