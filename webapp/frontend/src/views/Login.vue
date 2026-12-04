<template>
  <div class="login-wrap">
    <el-card class="login-card">
      <h2>登录 sync-guard</h2>
      <p class="muted">账号由管理员创建，不开放注册。</p>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="mb" />
      <el-form :model="form" @submit.prevent="submit">
        <el-form-item>
          <el-input v-model="form.username" placeholder="用户名" autocomplete="username" />
        </el-form-item>
        <el-form-item>
          <el-input v-model="form.password" type="password" show-password placeholder="密码" autocomplete="current-password" @keyup.enter="submit" />
        </el-form-item>
        <el-button type="primary" :loading="loading" style="width:100%" @click="submit">登录</el-button>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '@/stores/auth'

const auth = useAuth()
const router = useRouter()
const route = useRoute()
const form = reactive({ username: '', password: '' })
const loading = ref(false)
const error = ref('')

async function submit() {
  if (!form.username || !form.password) { error.value = '请输入用户名和密码'; return }
  loading.value = true; error.value = ''
  try {
    await auth.login(form.username.trim(), form.password)
    const next = (route.query.next as string) || '/'
    router.push(next.startsWith('/') ? next : '/')
  } catch (e: any) {
    error.value = e.message || '登录失败'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-wrap { height: 100vh; display: grid; place-items: center; background: var(--sg-bg); }
.login-card { width: 380px; }
.login-card h2 { margin: 0 0 6px; font-size: 18px; }
.mb { margin-bottom: 14px; }
</style>