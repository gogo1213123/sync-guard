<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>连接</h2>
        <div class="desc">连接档案只存非密码字段；密码在测试时输入，不落盘</div>
      </div>
      <div>
        <el-button @click="load" :loading="loading">刷新</el-button>
        <el-tooltip :disabled="auth.isAdmin" content="需要管理员权限">
          <span><el-button type="primary" :disabled="!auth.isAdmin" @click="openCreate">新增连接</el-button></span>
        </el-tooltip>
      </div>
    </div>

    <el-card shadow="never">
      <el-table v-if="items.length" :data="items" size="small" @sort-change="noop">
        <el-table-column prop="name" label="名称" min-width="150" sortable />
        <el-table-column prop="dialect" label="方言" width="110" sortable />
        <el-table-column prop="dsn" label="DSN" min-width="320"><template #default="{ row }"><span class="mono">{{ row.dsn }}</span></template></el-table-column>
        <el-table-column prop="store" label="来源" width="90"><template #default="{ row }"><el-tag size="small" :type="row.store === 'repo' ? 'info' : 'warning'">{{ row.store }}</el-tag></template></el-table-column>
        <el-table-column prop="note" label="备注" min-width="160" />
        <el-table-column label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能测试连接">
              <span><el-button size="small" :disabled="!auth.canOperate" @click="openTest(row)">测试</el-button></span>
            </el-tooltip>
            <el-tooltip :disabled="auth.isAdmin" content="需要管理员权限">
              <span><el-button size="small" type="danger" plain :disabled="!auth.isAdmin" @click="remove(row)">删除</el-button></span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-tip">
        还没有连接档案。管理员可以用「新增连接」添加；命令行：<code>syncguard conn add --name xxx --dsn ...</code>
      </div>
    </el-card>

    <!-- 测试连接 -->
    <el-dialog v-model="testVisible" :title="`测试连接：${current?.name || ''}`" width="460px">
      <p class="muted mono">{{ current?.dsn }}</p>
      <el-input v-model="password" type="password" show-password placeholder="密码（可留空，用环境变量/免密）" />
      <el-alert v-if="testResult" :type="testResult.ok ? 'success' : 'error'" :closable="false" show-icon style="margin-top:12px"
                :title="testResult.ok ? `连接成功：${testResult.server_version}` : testResult.error" />
      <template #footer>
        <el-button @click="testVisible = false">关闭</el-button>
        <el-button type="primary" :loading="testing" @click="doTest">测试</el-button>
      </template>
    </el-dialog>

    <!-- 新增连接 -->
    <el-dialog v-model="createVisible" title="新增连接" width="520px">
      <el-form label-width="76px">
        <el-form-item label="名称"><el-input v-model="form.name" placeholder="例如 pg_local" /></el-form-item>
        <el-form-item label="DSN"><el-input v-model="form.dsn" placeholder="postgresql://user@host:5432/db（不要带密码）" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.note" /></el-form-item>
        <el-form-item label="存放">
          <el-radio-group v-model="form.store">
            <el-radio value="local">仓库外（真实连接）</el-radio>
            <el-radio value="repo">仓库内（仅 demo）</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <el-alert type="info" :closable="false" show-icon
                title="DSN 里带密码会被拒绝；密码在每次测试/执行时输入" />
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'

const auth = useAuth()
const loading = ref(false)
const items = ref<any[]>([])
const current = ref<any>(null)
const password = ref('')
const testing = ref(false)
const testVisible = ref(false)
const testResult = ref<any>(null)

const createVisible = ref(false)
const saving = ref(false)
const form = reactive({ name: '', dsn: '', note: '', store: 'local' })

function noop() {}

async function load() {
  loading.value = true
  try {
    const r = await api<any>('/connections')
    items.value = r.items || []
  } catch (e: any) {
    ElMessage.error(e.message)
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

async function doTest() {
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

function openCreate() {
  form.name = ''; form.dsn = ''; form.note = ''; form.store = 'local'
  createVisible.value = true
}

async function save() {
  saving.value = true
  try {
    await api('/connections', { method: 'POST', json: { ...form } })
    ElMessage.success('已保存')
    createVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm(`删除连接 ${row.name}？（不会删除数据库，只删档案）`, '确认', { type: 'warning' })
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