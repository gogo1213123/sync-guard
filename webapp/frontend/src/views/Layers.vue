<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据分层</h2>
        <div class="desc">自下而上：接口层 → 存储层 → 轻度中间层 → 融合中间层 → 中度中间层 → 企业模型 → 信息子层</div>
      </div>
      <el-button :loading="loading" @click="load">刷新</el-button>
    </div>

    <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

    <div class="layers">
      <el-card v-for="l in layers" :key="l.layer" shadow="never" class="layer-card" :class="{ empty: !l.tables.length }">
        <div class="layer-head">
          <b>{{ l.layer }}</b>
          <span class="hint">{{ l.desc }}</span>
          <span class="hint right">{{ l.tables.length }} 表 · {{ l.jobs.length }} 作业</span>
        </div>
        <div class="chips">
          <el-tag v-for="t in l.tables" :key="t" size="small" :title="t">{{ tableLabel(t) }}</el-tag>
          <span v-if="!l.tables.length" class="muted">（暂无）</span>
        </div>
        <div v-if="l.jobs.length" class="jobs">
          <span class="hint">作业：</span>
          <el-tag v-for="j in l.jobs" :key="j" size="small" type="info" :title="j">{{ jobLabel(j) }}</el-tag>
        </div>
      </el-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '@/api'
import { jobLabel, tableLabel } from '@/domainNames'

const layers = ref<any[]>([])
const loading = ref(false)
const warning = ref('')

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const r = await api<any>('/layers')
    layers.value = r.layers || []
  } catch (e: any) {
    layers.value = []
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.layers { display: flex; flex-direction: column; gap: 10px; }
.layer-card :deep(.el-card__body) { padding: 10px 14px; }
.layer-card.empty { opacity: .62; }
.layer-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.layer-head b { font-size: 15px; }
.layer-head .right { margin-left: auto; }
.hint { color: var(--sg-muted); font-size: 12px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; min-height: 22px; }
.jobs { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 8px; }
</style>
