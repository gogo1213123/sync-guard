<template>
  <div class="login-wrap">
    <span class="blob b1" aria-hidden="true"></span>
    <span class="blob b2" aria-hidden="true"></span>
    <span class="blob b3" aria-hidden="true"></span>

    <div class="login-panel">
      <div class="brand">
        <span class="logo">SG</span>
        <div>
          <div class="name">sync-guard</div>
          <div class="sub">医疗数据同步可靠性保障平台</div>
        </div>
      </div>

      <h2>登录</h2>
      <p class="muted tip">账号由管理员创建，不开放注册。</p>

      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="mb" />

      <el-form :model="form" @submit.prevent="submit">
        <el-form-item>
          <el-input v-model="form.username" size="large" placeholder="用户名" autocomplete="username">
            <template #prefix><el-icon><User /></el-icon></template>
          </el-input>
        </el-form-item>
        <el-form-item>
          <el-input v-model="form.password" size="large" type="password" show-password placeholder="密码"
                    autocomplete="current-password" @keyup.enter="submit">
            <template #prefix><el-icon><Lock /></el-icon></template>
          </el-input>
        </el-form-item>
        <el-button type="primary" size="large" :loading="loading" class="submit" @click="submit">登 录</el-button>
      </el-form>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Lock, User } from '@element-plus/icons-vue'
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
.login-wrap {
  position: relative; overflow: hidden; height: 100vh; display: grid; place-items: center;
  background: var(--sg-login-bg);
}
.blob { position: absolute; border-radius: 50%; filter: blur(70px); opacity: var(--sg-blob-opacity); }
.b1 { width: 420px; height: 420px; left: -120px; top: -140px; background: #7aa2ff; }
.b2 { width: 360px; height: 360px; right: -90px; top: 10%; background: #4dd4ac; opacity: .8; }
.b3 { width: 420px; height: 420px; left: 30%; bottom: -220px; background: #b197fc; opacity: .8; }
.login-panel {
  position: relative; z-index: 1; width: 400px; max-width: calc(100vw - 32px);
  padding: 34px 34px 30px;
  background: var(--sg-panel); border: 1px solid var(--sg-line); border-radius: 22px;
  box-shadow: 0 24px 60px rgba(30, 50, 90, .14);
}
.brand { display: flex; align-items: center; gap: 12px; margin-bottom: 22px; }
.logo {
  width: 42px; height: 42px; border-radius: 12px; flex: none;
  display: grid; place-items: center; color: #fff; font-weight: 800; letter-spacing: .5px;
  background: linear-gradient(135deg, #4f8cff 0%, #22c1a4 100%);
  box-shadow: 0 6px 16px rgba(59, 110, 246, .30);
}
.name { font-weight: 700; font-size: 17px; letter-spacing: .2px; }
.sub { font-size: 12px; color: var(--sg-muted); }
.login-panel h2 { margin: 0 0 4px; font-size: 20px; }
.tip { margin: 0 0 18px; font-size: 13px; }
.mb { margin-bottom: 14px; }
.submit { width: 100%; margin-top: 4px; letter-spacing: 2px; }
</style>
