<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>用户管理</h2>
        <div class="desc">管理后台账号、角色与启用状态；不能停用或降级当前登录账号，系统至少保留一个启用的管理员</div>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-button type="primary" @click="openCreate">新建用户</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <template #header>
        <div class="card-head">
          <b>账号列表</b>
          <span class="hint">共 {{ items.length }} 个账号</span>
        </div>
      </template>

      <el-table v-loading="loading" :data="items" size="small" empty-text="暂无用户">
        <el-table-column prop="username" label="用户名" min-width="180">
          <template #default="{ row }">
            <span class="mono">{{ row.username }}</span>
            <el-tag v-if="isSelf(row)" size="small" type="info" class="self-tag">当前账号</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="角色" width="170">
          <template #default="{ row }">
            <el-tag size="small" :type="roleTagType(row.role)">{{ roleLabel(row.role) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.active ? 'success' : 'info'">
              {{ row.active ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="190">
          <template #default="{ row }">
            <span class="muted">{{ formatTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{ row }">
            <div class="ops">
              <el-tooltip :disabled="!isSelf(row)" content="不能降级当前登录的账号" placement="top">
                <span>
                  <el-button size="small" :disabled="isSelf(row)" @click="openRole(row)">改角色</el-button>
                </span>
              </el-tooltip>
              <el-button size="small" @click="openPassword(row)">重置密码</el-button>
              <el-tooltip :disabled="!isSelf(row)" content="不能停用当前登录的账号" placement="top">
                <span>
                  <el-button
                    size="small"
                    :type="row.active ? 'danger' : 'success'"
                    plain
                    :disabled="isSelf(row)"
                    :loading="togglingUser === row.username"
                    @click="toggleActive(row)"
                  >
                    {{ row.active ? '停用' : '启用' }}
                  </el-button>
                </span>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      v-model="createVisible"
      title="新建用户"
      width="460px"
      :close-on-click-modal="false"
      @closed="resetCreateForm"
    >
      <el-form ref="createFormRef" :model="createForm" :rules="createRules" label-width="82px" @submit.prevent="submitCreate">
        <el-form-item label="用户名" prop="username">
          <el-input v-model="createForm.username" maxlength="32" placeholder="2~32 位字母、数字、_ . -" />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input v-model="createForm.password" type="password" show-password placeholder="至少 8 位" />
        </el-form-item>
        <el-form-item label="角色" prop="role">
          <el-select v-model="createForm.role" style="width: 100%">
            <el-option v-for="r in roleOptions" :key="r.value" :label="r.label" :value="r.value" />
          </el-select>
          <div class="role-hint muted small">{{ roleDesc(createForm.role) }}</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="roleVisible"
      :title="`修改角色：${roleTarget?.username || ''}`"
      width="430px"
      :close-on-click-modal="false"
    >
      <el-form label-width="82px" @submit.prevent="submitRole">
        <el-form-item label="当前角色">
          <el-tag size="small" :type="roleTagType(roleTarget?.role)">
            {{ roleLabel(roleTarget?.role) }}
          </el-tag>
        </el-form-item>
        <el-form-item label="新角色" required>
          <el-select v-model="newRole" style="width: 100%">
            <el-option v-for="r in roleOptions" :key="r.value" :label="r.label" :value="r.value" />
          </el-select>
          <div class="role-hint muted small">{{ roleDesc(newRole) }}</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="roleVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="saving"
          :disabled="!roleTarget || newRole === roleTarget.role"
          @click="submitRole"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="passwordVisible"
      :title="`重置密码：${passwordTarget?.username || ''}`"
      width="440px"
      :close-on-click-modal="false"
      @closed="resetPasswordForm"
    >
      <el-form
        ref="passwordFormRef"
        :model="passwordForm"
        :rules="passwordRules"
        label-width="90px"
        @submit.prevent
      >
        <el-form-item label="新密码" prop="password">
          <el-input
            v-model="passwordForm.password"
            type="password"
            show-password
            placeholder="至少 8 位"
            @keyup.enter="submitPassword"
          />
        </el-form-item>
      </el-form>
      <p class="muted tip">重置后，该账号下次登录需使用新密码。</p>
      <template #footer>
        <el-button @click="passwordVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitPassword">确认重置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'

type Role = 'viewer' | 'operator' | 'admin'

interface UserRow {
  username: string
  role: Role
  active: boolean
  created_at: string
}

const auth = useAuth()
const loading = ref(false)
const saving = ref(false)
const togglingUser = ref('')
const items = ref<UserRow[]>([])

const roleOptions: { value: Role; label: string; desc: string }[] = [
  { value: 'viewer', label: '只读', desc: '只能看（数据 / 作业 / 运行记录），不能改任何东西' },
  { value: 'operator', label: '操作员', desc: '能建 / 改 / 跑自己的作业、映射、调度、规则表；能新建 / 测试 / 删除本机连接（不能管账号）' },
  { value: 'admin', label: '管理员', desc: '操作员全部权限 + 用户管理 + 仅管理员可见的测试库连接' }
]

const createVisible = ref(false)
const createFormRef = ref<FormInstance>()
const createForm = reactive<{ username: string; password: string; role: Role }>({
  username: '',
  password: '',
  role: 'viewer'
})
const createRules: FormRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: /^[A-Za-z0-9_.-]{2,32}$/,
      message: '用户名需为 2~32 位字母、数字、下划线、点或连字符',
      trigger: 'blur'
    }
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 8, message: '密码至少 8 位', trigger: 'blur' }
  ],
  role: [{ required: true, message: '请选择角色', trigger: 'change' }]
}

const roleVisible = ref(false)
const roleTarget = ref<UserRow | null>(null)
const newRole = ref<Role>('viewer')

const passwordVisible = ref(false)
const passwordTarget = ref<UserRow | null>(null)
const passwordFormRef = ref<FormInstance>()
const passwordForm = reactive({ password: '' })
const passwordRules: FormRules = {
  password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 8, message: '密码至少 8 位', trigger: 'blur' }
  ]
}

function isSelf(row: UserRow) {
  return !!auth.user && auth.user.username === row.username
}

function roleLabel(role?: string) {
  return roleOptions.find(r => r.value === role)?.label || role || '—'
}

function roleDesc(role?: string) {
  return roleOptions.find(r => r.value === role)?.desc || ''
}

function roleTagType(role?: string): 'danger' | 'warning' | 'info' {
  if (role === 'admin') return 'danger'
  if (role === 'operator') return 'warning'
  return 'info'
}

function formatTime(value?: string) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleString('zh-CN', { hour12: false })
}

async function load() {
  loading.value = true
  try {
    const r = await api<{ items: UserRow[] }>('/users')
    items.value = r.items || []
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

function resetCreateForm() {
  createForm.username = ''
  createForm.password = ''
  createForm.role = 'viewer'
  createFormRef.value?.clearValidate()
}

function openCreate() {
  resetCreateForm()
  createVisible.value = true
}

async function submitCreate() {
  if (saving.value) return
  createForm.username = createForm.username.trim()
  const valid = await createFormRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  try {
    await api('/users', {
      method: 'POST',
      json: {
        username: createForm.username,
        password: createForm.password,
        role: createForm.role
      }
    })
    ElMessage.success('已创建用户')
    createVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

function openRole(row: UserRow) {
  if (isSelf(row)) return
  roleTarget.value = row
  newRole.value = row.role
  roleVisible.value = true
}

async function submitRole() {
  if (saving.value || !roleTarget.value || newRole.value === roleTarget.value.role) return
  saving.value = true
  try {
    await api(`/users/${encodeURIComponent(roleTarget.value.username)}/role`, {
      method: 'POST',
      json: { role: newRole.value }
    })
    ElMessage.success('角色已更新')
    roleVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

function resetPasswordForm() {
  passwordForm.password = ''
  passwordFormRef.value?.clearValidate()
}

function openPassword(row: UserRow) {
  passwordTarget.value = row
  resetPasswordForm()
  passwordVisible.value = true
}

async function submitPassword() {
  if (saving.value || !passwordTarget.value) return
  const valid = await passwordFormRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  try {
    await api(`/users/${encodeURIComponent(passwordTarget.value.username)}/password`, {
      method: 'POST',
      json: { password: passwordForm.password }
    })
    ElMessage.success('密码已重置')
    passwordVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function toggleActive(row: UserRow) {
  if (isSelf(row) || togglingUser.value) return
  const action = row.active ? '停用' : '启用'
  try {
    await ElMessageBox.confirm(`确认${action}用户 ${row.username}？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  togglingUser.value = row.username
  try {
    await api(`/users/${encodeURIComponent(row.username)}/active`, {
      method: 'POST',
      json: { active: !row.active }
    })
    ElMessage.success(`已${action}用户 ${row.username}`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    togglingUser.value = ''
  }
}

onMounted(load)
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.card-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.hint { color: var(--sg-muted); font-size: 12px; }
.self-tag { margin-left: 8px; }
.ops { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ops > span { display: inline-flex; }
.role-hint { margin-top: 4px; line-height: 1.5; font-size: 12px; }
.tip { margin: 4px 0 0; font-size: 12px; }
</style>
