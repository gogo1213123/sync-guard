<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>数据连接</h2>
        <div class="desc">连接档案只存非密码字段；密码在测试/执行时输入，不落盘</div>
      </div>
      <div>
        <el-button @click="load" :loading="loading">刷新</el-button>
        <el-tooltip :disabled="auth.canOperate" content="需要操作员及以上权限">
          <span><el-button type="primary" :disabled="!auth.canOperate" @click="openWizard">新建连接</el-button></span>
        </el-tooltip>
      </div>
    </div>

    <el-alert v-if="warning" :title="warning" type="error" :closable="false" show-icon style="margin-bottom: 12px" />

    <el-card shadow="never">
      <el-table v-if="items.length" :data="items" size="small">
        <el-table-column prop="name" label="连接名称" min-width="150" sortable />
        <el-table-column label="类型" width="130">
          <template #default="{ row }">
            <span class="type-chip" :class="row.dialect">
              <i class="dot" />{{ displayType(row.dialect) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="主机:端口" min-width="170">
          <template #default="{ row }">
            <span v-if="row.host" class="mono">{{ row.host }}:{{ row.port }}</span>
            <span v-else class="mono muted">{{ row.dsn }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="database" label="初始数据库" min-width="130" />
        <el-table-column prop="username" label="用户名" min-width="110" />
        <el-table-column label="来源" width="160">
          <template #default="{ row }">
            <el-tag size="small" :type="row.store === 'repo' ? 'info' : 'warning'">{{ row.store === 'repo' ? '仓库内' : '本机' }}</el-tag>
            <el-tag v-if="row.admin_only" size="small" type="danger" effect="plain" style="margin-left:4px">仅管理员</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能测试连接">
              <span><el-button size="small" :disabled="!auth.canOperate" @click="openTest(row)">测试</el-button></span>
            </el-tooltip>
            <el-tooltip :disabled="auth.canOperate && row.store !== 'repo'"
                        :content="row.store === 'repo' ? '仓库内 demo 档案只读，要删请编辑 connections.yaml' : '需要操作员及以上权限'">
              <span><el-button size="small" type="danger" plain :disabled="!auth.canOperate || row.store === 'repo'" @click="remove(row)">删除</el-button></span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
      <div v-else-if="warning" class="empty-tip">数据连接加载失败，请点击「刷新」重试。</div><div v-else class="empty-tip">
        还没有连接档案。点右上角「新建连接」，或命令行：<code>syncguard conn add --name xxx --dsn ...</code>
      </div>
    </el-card>

    <!-- 测试已有连接 -->
    <el-dialog v-model="testVisible" :title="`测试连接：${current?.name || ''}`" width="460px">
      <p class="muted mono">{{ current?.dsn }}</p>
      <el-input v-model="password" type="password" show-password placeholder="密码（可留空，用环境变量/免密）" />
      <el-alert v-if="testResult" :type="testResult.ok ? 'success' : 'error'" :closable="false" show-icon style="margin-top:12px"
                :title="testResult.ok ? `连接成功：${testResult.server_version}` : testResult.error" />
      <template #footer>
        <el-button @click="testVisible = false">关闭</el-button>
        <el-button type="primary" :loading="testing" @click="doTestExisting">测试</el-button>
      </template>
    </el-dialog>

    <!-- 新建连接向导 -->
    <el-dialog v-model="wizardVisible" title="新建连接" width="680px" :close-on-click-modal="false">
      <el-steps :active="step" simple style="margin-bottom:18px">
        <el-step title="选择类型" />
        <el-step title="填写连接信息" />
      </el-steps>

      <!-- 第 1 步：选类型 -->
      <div v-if="step === 1" class="type-grid">
        <div v-for="t in types" :key="t.type" class="type-card" :class="{ active: form.type === t.type }"
             @click="pickType(t)">
          <div class="type-logo" :class="t.type">{{ t.type === 'postgres' ? 'PG' : 'MY' }}</div>
          <div class="type-name">{{ t.display }}</div>
          <div class="muted small">默认端口 {{ t.default_port }}</div>
        </div>
      </div>

      <!-- 第 2 步：连接信息 -->
      <div v-else>
        <el-form label-width="96px">
          <el-form-item label="连接名称" required>
            <el-input v-model="form.name" placeholder="例如 pg_local" />
          </el-form-item>
          <el-form-item label="主机" required>
            <el-input v-model="form.host" placeholder="127.0.0.1" />
          </el-form-item>
          <el-form-item label="端口" required>
            <el-input-number v-model="form.port" :min="1" :max="65535" controls-position="right" style="width:180px" />
          </el-form-item>
          <el-form-item label="初始数据库">
            <el-input v-model="form.database" placeholder="例如 syncguard_dst" />
          </el-form-item>
          <el-form-item label="用户名">
            <el-input v-model="form.username" placeholder="例如 syncguard" />
          </el-form-item>
          <el-form-item label="密码">
            <el-input v-model="form.password" type="password" show-password placeholder="仅用于本次测试，不会保存" />
          </el-form-item>
          <el-form-item label="保存密码">
            <el-checkbox v-model="form.savePassword" disabled />
            <span class="muted small" style="margin-left:8px">本系统不保存密码，每次连接时输入</span>
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="form.note" />
          </el-form-item>
          <el-form-item v-if="auth.isAdmin" label="可见性">
            <el-checkbox v-model="form.adminOnly">仅管理员可见（测试库）</el-checkbox>
            <span class="muted small" style="margin-left:8px">勾上后其他账号看不到这个连接</span>
          </el-form-item>
        </el-form>

        <el-alert v-if="probeResult" :type="probeResult.ok ? 'success' : 'error'" :closable="false" show-icon
                  :title="probeResult.ok ? `连接成功：${probeResult.server_version}` : probeResult.error" />
      </div>

      <template #footer>
        <el-button @click="wizardVisible = false">取消</el-button>
        <el-button v-if="step === 2" @click="step = 1">上一步</el-button>
        <el-button v-if="step === 2" :loading="probing" @click="probe">测试连接</el-button>
        <el-button v-if="step === 1" type="primary" :disabled="!form.type" @click="step = 2">下一步</el-button>
        <el-button v-else type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'

const auth = useAuth()
const loading = ref(false)
const warning = ref('')
const items = ref<any[]>([])
const types = ref<any[]>([])

const current = ref<any>(null)
const password = ref('')
const testing = ref(false)
const testVisible = ref(false)
const testResult = ref<any>(null)

const wizardVisible = ref(false)
const step = ref(1)
const probing = ref(false)
const saving = ref(false)
const probeResult = ref<any>(null)
const form = reactive({
  name: '', type: '', host: '127.0.0.1', port: 5432,
  database: '', username: '', password: '', savePassword: false, note: '',
  adminOnly: false
})

function displayType(t: string) {
  return t === 'postgres' ? 'PostgreSQL' : t === 'mysql' ? 'MySQL' : t
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    const [c, t] = await Promise.all([api<any>('/connections'), api<any>('/connection-types')])
    items.value = c.items || []
    types.value = t.items || []
  } catch (e: any) {
    // 刷新失败保留旧列表，错误用持久提示承接
    warning.value = e?.message || '数据连接加载失败'
  } finally {
    loading.value = false
  }
}

function openTest(row: any) {
  current.value = row
  password.value = ''
  testResult.value = null
  testVisible.value = true
}

async function doTestExisting() {
  testing.value = true
  testResult.value = null
  try {
    const r = await api<any>(`/connections/${encodeURIComponent(current.value.name)}/test`,
      { method: 'POST', json: { password: password.value || undefined } })
    testResult.value = r
  } catch (e: any) {
    testResult.value = { ok: false, error: e.message }
  } finally {
    testing.value = false
  }
}

function openWizard() {
  step.value = 1
  Object.assign(form, {
    name: '', type: '', host: '127.0.0.1', port: 5432,
    database: '', username: '', password: '', savePassword: false, note: '',
    adminOnly: false
  })
  probeResult.value = null
  wizardVisible.value = true
}

function pickType(t: any) {
  form.type = t.type
  form.port = t.default_port
  // 不预填数据库名 / 用户名：填错了（比如默认 postgres）会建出一条连不上的连接
  probeResult.value = null
}

// 改了任何字段，之前那次「测试连接」就不算数了
watch(
  () => [form.type, form.host, form.port, form.database, form.username, form.password],
  () => { probeResult.value = null }
)

function checkFields(): boolean {
  if (!String(form.host || '').trim()) { ElMessage.warning('请填写主机'); return false }
  if (!String(form.database || '').trim()) { ElMessage.warning('请填写数据库名'); return false }
  if (!String(form.username || '').trim()) { ElMessage.warning('请填写用户名'); return false }
  return true
}

async function probe() {
  if (!checkFields()) return
  probing.value = true
  probeResult.value = null
  try {
    const r = await api<any>('/connections/probe', {
      method: 'POST',
      json: {
        type: form.type, host: form.host, port: form.port,
        database: form.database, username: form.username,
        password: form.password || undefined
      }
    })
    probeResult.value = r
  } catch (e: any) {
    probeResult.value = { ok: false, error: e.message }
  } finally {
    probing.value = false
  }
}

async function save() {
  if (!form.name.trim()) { ElMessage.warning('请填写连接名称'); return }
  if (!checkFields()) return
  if (!probeResult.value?.ok) {
    ElMessage.warning('请先点「测试连接」，连接成功后再保存')
    return
  }
  saving.value = true
  try {
    await api('/connections', {
      method: 'POST',
      json: {
        name: form.name.trim(), type: form.type, host: form.host, port: form.port,
        database: form.database, username: form.username, note: form.note, store: 'local',
        admin_only: form.adminOnly
      }
    })
    ElMessage.success('已保存连接')
    wizardVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function remove(row: any) {
  // 仓库内 demo 档案只读：真删了会把仓库里的 connections.yaml 清空
  if (row.store === 'repo') return
  try {
    await ElMessageBox.confirm(`删除连接 ${row.name}？（只删档案，不动数据库）`, '确认', { type: 'warning' })
  } catch { return }
  try {
    await api(`/connections/${encodeURIComponent(row.name)}?store=${row.store}`, { method: 'DELETE' })
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  }
}

onMounted(load)
</script>

<style scoped>
.type-chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; }
.type-chip .dot { width: 8px; height: 8px; border-radius: 50%; background: #999; }
.type-chip.postgres .dot { background: #336791; }
.type-chip.mysql .dot { background: #00758f; }
.type-grid { display: flex; gap: 16px; padding: 8px 4px 4px; }
.type-card {
  flex: 1; border: 1px solid var(--sg-line); border-radius: 10px; padding: 18px;
  cursor: pointer; text-align: center; transition: .15s;
}
.type-card:hover { border-color: var(--sg-primary); }
.type-card.active { border-color: var(--sg-primary); box-shadow: 0 0 0 2px rgba(47,111,143,.15); }
.type-logo {
  width: 46px; height: 46px; border-radius: 12px; margin: 0 auto 10px;
  color: #fff; font-weight: 700; display: grid; place-items: center; letter-spacing: .5px;
}
.type-logo.postgres { background: #336791; }
.type-logo.mysql { background: #00758f; }
.type-name { font-weight: 600; margin-bottom: 2px; }
.small { font-size: 12px; }
</style>