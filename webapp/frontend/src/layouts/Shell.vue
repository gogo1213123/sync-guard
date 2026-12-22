<template>
  <el-container class="shell">
    <el-aside :width="collapse ? '64px' : '212px'" class="aside">
      <div class="brand" @click="router.push('/')">
        <span class="logo">SG</span>
        <span v-if="!collapse" class="name">sync-guard</span>
      </div>
      <el-menu :collapse="collapse" :default-active="active" class="menu" @select="onSelect">
        <el-menu-item index="/">总览</el-menu-item>
        <el-menu-item index="/connections">连接</el-menu-item>
        <el-menu-item index="/jobs">作业</el-menu-item>
        <el-menu-item index="/query">数据查询</el-menu-item>
        <el-menu-item index="/runs">运行记录</el-menu-item>
        <el-menu-item index="/indicators">指标开发</el-menu-item>
        <el-menu-item index="/mapping">映射</el-menu-item>
        <el-menu-item index="/std">数据标准</el-menu-item>
        <el-menu-item index="/quality">数据质量</el-menu-item>
        <el-menu-item index="/catalog">数仓目录</el-menu-item>
        <el-menu-item index="/metadata">元数据</el-menu-item>
        <el-menu-item index="/layers">数据分层</el-menu-item>
        <el-menu-item index="/security">安全管理</el-menu-item>
        <el-menu-item index="/schedule">作业调度</el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="header">
        <el-button text @click="collapse = !collapse">☰</el-button>
        <span class="title">医疗数据同步可靠性保障</span>
        <div class="spacer" />
        <el-switch v-model="dark" active-text="暗色" @change="applyTheme" />
        <el-dropdown @command="onCommand">
          <span class="user">{{ auth.displayName }}</span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="logout">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </el-header>
      <el-main class="main"><router-view /></el-main>
    </el-container>
  </el-container>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuth } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuth()
const collapse = ref(window.innerWidth < 1024)
const dark = ref(document.documentElement.classList.contains('dark'))

const active = computed(() => route.path)

function applyTheme(v: string | number | boolean) {
  const on = Boolean(v)
  document.documentElement.classList.toggle('dark', on)
  localStorage.setItem('sg-theme', on ? 'dark' : 'light')
}

async function onCommand(cmd: string) {
  if (cmd === 'logout') {
    await auth.logout()
    router.push('/login')
  }
}

function onSelect(index: string) {
  if (index.startsWith('/__')) ElMessage.info('该页面还在迁移中，请先用命令行')
  else router.push(index)
}
</script>

<style scoped>
.shell { height: 100vh; }
.aside { background: var(--sg-panel); border-right: 1px solid var(--sg-line); transition: width .2s; }
.brand { display: flex; align-items: center; gap: 8px; padding: 16px 18px; cursor: pointer; }
.logo { width: 28px; height: 28px; border-radius: 8px; background: var(--sg-primary); color: #fff; display: grid; place-items: center; font-weight: 700; font-size: 13px; }
.name { font-weight: 700; letter-spacing: .3px; }
.menu { border-right: none; background: transparent; }
.header { display: flex; align-items: center; gap: 12px; background: var(--sg-panel); border-bottom: 1px solid var(--sg-line); }
.title { font-weight: 600; font-size: 14px; }
.spacer { flex: 1; }
.user { cursor: pointer; color: var(--sg-text); font-size: 13px; }
.main { background: var(--sg-bg); padding: 0; overflow: auto; }
</style>