<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>作业</h2>
        <div class="desc">jobs/*.yaml 中的同步作业与映射规格</div>
      </div>
      <div>
        <el-button @click="router.push('/runs')">运行记录</el-button>
        <el-button @click="load" :loading="loading">刷新</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-table v-if="items.length" :data="items" size="small">
        <el-table-column prop="id" label="作业" min-width="180"><template #default="{ row }"><span class="mono">{{ row.id }}</span></template></el-table-column>
        <el-table-column prop="type" label="类型" width="100"><template #default="{ row }"><el-tag size="small" :type="row.type === 'mapping' ? 'warning' : 'success'">{{ row.type }}</el-tag></template></el-table-column>
        <el-table-column label="源 → 目标" min-width="260">
          <template #default="{ row }">
            <span class="mono">{{ row.source_table }}</span>
            <span class="muted"> → </span>
            <span class="mono">{{ row.target_table }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="write_mode" label="写模式" width="100" />
        <el-table-column prop="field_count" label="字段数" width="90" />
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
              <span>
                <el-button size="small" :disabled="!auth.canOperate || row.type === 'mapping'" @click="preflight(row)">预检</el-button>
                <el-button size="small" type="primary" :loading="running === row.id"
                           :disabled="!auth.canOperate || row.type === 'mapping'" @click="run(row)">运行</el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">jobs/ 目录下还没有可执行的作业配置。</div>
    </el-card>

    <el-dialog v-model="pfVisible" :title="`预检：${pfJob}`" width="560px">
      <el-table :data="pfChecks" size="small" max-height="360">
        <el-table-column prop="level" label="级别" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.level === 'FAIL' ? 'danger' : row.level === 'WARN' ? 'warning' : 'success'">{{ row.level }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="代码" width="90" />
        <el-table-column prop="message" label="说明" />
      </el-table>
      <template #footer><el-button @click="pfVisible = false">关闭</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElNotification } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'

const auth = useAuth()
const router = useRouter()
const loading = ref(false)
const items = ref<any[]>([])
const running = ref('')
const pfVisible = ref(false)
const pfJob = ref('')
const pfChecks = ref<any[]>([])

async function load() {
  loading.value = true
  try {
    const r = await api<any>('/jobs')
    items.value = r.items || []
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

async function preflight(row: any) {
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(row.id)}/preflight`, { method: 'POST', json: {} })
    pfJob.value = row.id
    pfChecks.value = r.checks || []
    pfVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message)
  }
}

async function run(row: any) {
  running.value = row.id
  try {
    const r = await api<any>(`/jobs/${encodeURIComponent(row.id)}/run`, { method: 'POST', json: {} })
    const s = r.stats || {}
    if (s.aggregate) {
      ElNotification({ title: '聚合完成', type: 'success', message: `${s.table}：${s.written} 行` })
    } else {
      ElNotification({ title: '同步完成', type: 'success',
        message: `批次 ${s.batch_id}：读 ${s.read} 写 ${s.written}` })
    }
    await load()
  } catch (e: any) {
    ElNotification({ title: '执行失败', type: 'error', message: e.message })
  } finally {
    running.value = ''
  }
}

onMounted(load)
</script>