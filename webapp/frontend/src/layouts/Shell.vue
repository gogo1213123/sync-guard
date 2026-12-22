<template>
  <el-container class="shell">
    <el-aside :width="collapse ? '64px' : '232px'" class="aside">
      <div class="brand" @click="router.push('/')">
        <span class="logo">SG</span>
        <span v-if="!collapse" class="brand-text">
          <span class="name">sync-guard</span>
          <span class="sub">医疗数据同步可靠性保障</span>
        </span>
      </div>

      <el-scrollbar class="nav-scroll">
        <el-menu :collapse="collapse" :default-active="active" class="menu" @select="onSelect">
          <template v-for="g in nav" :key="g.title">
            <div v-if="!collapse" class="nav-group">{{ g.title }}</div>
            <el-menu-item v-for="it in g.items" :key="it.path" :index="it.path">
              <el-icon><component :is="it.icon" /></el-icon>
              <template #title>{{ it.label }}</template>
            </el-menu-item>
          </template>
        </el-menu>
      </el-scrollbar>

      <div v-if="!collapse" class="aside-foot"><i />本地部署 · 127.0.0.1</div>
    </el-aside>

    <el-container class="right">
      <el-header class="header">
        <el-button text class="icon-btn" @click="collapse = !collapse">
          <el-icon :size="18"><Expand v-if="collapse" /><Fold v-else /></el-icon>
        </el-button>
        <div class="crumb">
          <span class="crumb-root">sync-guard</span>
          <span class="crumb-sep">/</span>
          <span class="crumb-page">{{ pageTitle }}</span>
        </div>
        <div class="spacer" />
        <el-tooltip :content="dark ? '切到浅色' : '切到深色'" placement="bottom">
          <el-button text circle class="icon-btn" @click="toggleTheme">
            <el-icon :size="17"><Sunny v-if="dark" /><Moon v-else /></el-icon>
          </el-button>
        </el-tooltip>
        <el-dropdown @command="onCommand">
          <span class="user">
            <span class="avatar">{{ initial }}</span>
            <span class="user-name">{{ auth.displayName }}</span>
            <el-icon class="caret" :size="12"><ArrowDown /></el-icon>
          </span>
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
import {
  ArrowDown, CircleCheck, Collection, Connection, DataAnalysis, Expand, Fold, Grid,
  List, Lock, Moon, Notebook, Odometer, Search, Share, Sunny, Tickets, Timer, TrendCharts
} from '@element-plus/icons-vue'
import { useAuth } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuth()
const collapse = ref(window.innerWidth < 1024)
const dark = ref(document.documentElement.classList.contains('dark'))

const nav = [
  { title: '工作台', items: [{ label: '总览', path: '/', icon: Odometer }] },
  { title: '数据接入', items: [
    { label: '连接', path: '/connections', icon: Connection },
    { label: '作业', path: '/jobs', icon: Tickets },
    { label: '作业调度', path: '/schedule', icon: Timer },
    { label: '运行记录', path: '/runs', icon: List }
  ] },
  { title: '数据开发', items: [
    { label: '数据查询', path: '/query', icon: Search },
    { label: '指标开发', path: '/indicators', icon: TrendCharts },
    { label: '映射', path: '/mapping', icon: Share },
    { label: '数据标准', path: '/std', icon: Collection }
  ] },
  { title: '数据治理', items: [
    { label: '数据质量', path: '/quality', icon: CircleCheck },
    { label: '数仓目录', path: '/catalog', icon: Notebook },
    { label: '元数据', path: '/metadata', icon: DataAnalysis },
    { label: '数据分层', path: '/layers', icon: Grid },
    { label: '安全管理', path: '/security', icon: Lock }
  ] }
]

const active = computed(() => route.path)
const pageTitle = computed(() => (route.meta.title as string) || '总览')
const initial = computed(() => (auth.user?.username || '?').slice(0, 1).toUpperCase())

function toggleTheme() {
  dark.value = !dark.value
  applyTheme(dark.value)
}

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
.aside {
  display: flex; flex-direction: column; overflow: hidden;
  background: linear-gradient(180deg, var(--sg-side-bg) 0%, var(--sg-side-bg-2) 100%);
  border-right: 1px solid rgba(0, 0, 0, .18);
  transition: width .2s ease;
}
.brand { display: flex; align-items: center; gap: 10px; padding: 16px 16px 12px; cursor: pointer; flex: none; }
.logo {
  width: 32px; height: 32px; border-radius: 10px; flex: none;
  display: grid; place-items: center; color: #fff; font-weight: 800; font-size: 13px; letter-spacing: .5px;
  background: linear-gradient(135deg, #4f8cff 0%, #22c1a4 100%);
  box-shadow: 0 4px 14px rgba(34, 140, 255, .35);
}
.brand-text { display: flex; flex-direction: column; overflow: hidden; line-height: 1.25; }
.name { color: #fff; font-weight: 700; font-size: 14.5px; letter-spacing: .3px; white-space: nowrap; }
.sub { color: var(--sg-side-dim); font-size: 10.5px; white-space: nowrap; letter-spacing: .2px; }

.nav-scroll { flex: 1; min-height: 0; }
.nav-group { padding: 14px 20px 4px; font-size: 11px; letter-spacing: 1.2px; color: var(--sg-side-dim); }
.menu {
  --el-menu-bg-color: transparent;
  --el-menu-text-color: var(--sg-side-text);
  --el-menu-hover-bg-color: rgba(255, 255, 255, .06);
  --el-menu-active-color: #ffffff;
  border-right: none;
  padding-bottom: 10px;
}
.menu :deep(.el-menu-item) {
  height: 40px; line-height: 40px; margin: 2px 10px; border-radius: 10px;
  font-size: 13.5px; color: var(--sg-side-text); transition: background .16s ease, color .16s ease;
}
.menu :deep(.el-menu-item .el-icon) { color: var(--sg-side-text); }
.menu :deep(.el-menu-item:hover) { background: rgba(255, 255, 255, .06); color: #fff; }
.menu :deep(.el-menu-item:hover .el-icon) { color: #fff; }
.menu :deep(.el-menu-item.is-active) {
  color: #fff; font-weight: 600;
  background: linear-gradient(90deg, rgba(109, 141, 255, .34), rgba(109, 141, 255, .06));
  box-shadow: inset 0 0 0 1px rgba(140, 170, 255, .22);
}
.menu :deep(.el-menu-item.is-active .el-icon) { color: #b9ccff; }
.menu.el-menu--collapse :deep(.el-menu-item) { margin: 2px 8px; padding: 0 !important; justify-content: center; }

.aside-foot { display: flex; align-items: center; gap: 7px; padding: 10px 18px 14px; font-size: 11px; color: var(--sg-side-dim); flex: none; }
.aside-foot i { width: 6px; height: 6px; border-radius: 50%; background: #38d6a4; box-shadow: 0 0 0 3px rgba(56, 214, 164, .18); }

.right { min-width: 0; }
.header {
  height: 56px; display: flex; align-items: center; gap: 8px; padding: 0 16px;
  background: var(--sg-header-bg); backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--sg-line);
}
.icon-btn { width: 32px; height: 32px; padding: 0; color: var(--sg-muted); }
.icon-btn:hover { color: var(--sg-primary); background: var(--sg-primary-soft); }
.crumb { display: flex; align-items: center; gap: 7px; font-size: 13px; margin-left: 4px; }
.crumb-root { color: var(--sg-muted); }
.crumb-sep { color: var(--sg-line-strong); }
.crumb-page { font-weight: 600; color: var(--sg-text); }
.spacer { flex: 1; }
.user { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; padding: 4px 8px 4px 4px; border-radius: 999px; transition: background .16s ease; }
.user:hover { background: var(--sg-primary-soft); }
.avatar {
  width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center;
  color: #fff; font-size: 12px; font-weight: 700;
  background: var(--sg-grad-primary);
}
.user-name { font-size: 13px; color: var(--sg-text); }
.caret { color: var(--sg-muted); }
.main {
  padding: 0; overflow: auto;
  background:
    radial-gradient(1100px 380px at 100% -12%, rgba(59, 110, 246, .08), transparent 62%),
    radial-gradient(900px 320px at -10% 108%, rgba(18, 184, 134, .06), transparent 60%),
    var(--sg-bg);
}
</style>
