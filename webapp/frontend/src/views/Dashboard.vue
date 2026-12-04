<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>总览</h2>
        <div class="desc">连接、作业与最近批次的当前状态</div>
      </div>
      <el-button @click="load" :loading="loading">刷新</el-button>
    </div>

    <div class="grid-cards">
      <el-card shadow="never"><div class="k">连接数</div><div class="v">{{ stats.connections }}</div><div class="muted">conn list</div></el-card>
      <el-card shadow="never"><div class="k">作业数</div><div class="v">{{ stats.jobs }}</div><div class="muted">jobs/*.yaml</div></el-card>
      <el-card shadow="never"><div class="k">最近批次</div><div class="v mono">{{ stats.lastBatch || '—' }}</div><div class="muted">{{ stats.lastStatus || '还没有批次' }}</div></el-card>
      <el-card shadow="never"><div class="k">最近写入行数</div><div class="v">{{ stats.lastRows }}</div><div class="muted">{{ stats.lastRps ? stats.lastRps + ' 行/秒' : '—' }}</div></el-card>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom:14px" />

    <el-card shadow="never">
      <template #header><b>最近批次</b></template>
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
import { api } from '@/api'

const loading = ref(false)
const warning = ref('')
const runs = ref<any[]>([])
const stats = reactive({ connections: 0, jobs: 0, lastBatch: '', lastStatus: '', lastRows: 0, lastRps: 0 })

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
.k { color: var(--sg-muted); font-size: 12px; }
.v { font-size: 22px; font-weight: 700; margin: 4px 0; }
</style>