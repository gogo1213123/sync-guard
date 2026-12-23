<template>
  <div class="shell">
    <header class="topbar">
      <div class="brand" @click="router.push('/')">
        <span class="logo">SG</span>
        <span class="bname">sync-guard</span>
      </div>
      <nav class="mtabs">
        <button v-for="m in visibleModules" :key="m.key" class="mtab" :class="{ on: curModule.key === m.key }"
                @click="goModule(m)">{{ m.label }}</button>
      </nav>
      <div class="spacer" />
      <el-tooltip content="使用指南" placement="bottom">
        <el-button text circle class="icon-btn" @click="router.push('/guide')">
          <el-icon :size="17"><QuestionFilled /></el-icon>
        </el-button>
      </el-tooltip>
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
    </header>

    <div class="body">
      <aside v-if="curModule.items.length > 1" class="aside">
        <button v-for="it in curModule.items" :key="it.path" class="navitem"
                :class="{ on: route.path === it.path }" @click="router.push(it.path)">
          <el-icon :size="15"><component :is="it.icon" /></el-icon>
          <span>{{ it.label }}</span>
        </button>
        <div class="aside-foot"><i />本地部署 · 127.0.0.1</div>
      </aside>
      <main class="main"><router-view /></main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowDown, CircleCheck, Clock, Collection, Connection, DataAnalysis, DataBoard, Grid, Histogram,
  List, Lock, Moon, Notebook, Odometer, QuestionFilled, Search, Share, Sunny, Tickets, Timer, TrendCharts, User
} from '@element-plus/icons-vue'
import { useAuth } from '@/stores/auth'

interface NavItem { label: string; path: string; icon: any; admin?: boolean }
interface ModuleDef { key: string; label: string; items: NavItem[] }

const router = useRouter()
const route = useRoute()
const auth = useAuth()
const dark = ref(document.documentElement.classList.contains('dark'))

const modules: ModuleDef[] = [
  { key: 'home', label: '总览', items: [{ label: '总览', path: '/', icon: Odometer }] },
  { key: 'dev', label: '数据开发', items: [
    { label: '开发工作台', path: '/studio', icon: DataBoard },
    { label: '指标开发', path: '/indicators', icon: TrendCharts },
    { label: '映射', path: '/mapping', icon: Share }
  ] },
  { key: 'integ', label: '数据集成', items: [
    { label: '连接', path: '/connections', icon: Connection },
    { label: '作业', path: '/jobs', icon: Tickets }
  ] },
  { key: 'ops', label: '运维中心', items: [
    { label: '运行记录', path: '/runs', icon: List },
    { label: '作业调度', path: '/schedule', icon: Timer },
    { label: '任务队列', path: '/tasks', icon: Clock }
  ] },
  { key: 'map', label: '数据地图', items: [
    { label: '数仓目录', path: '/catalog', icon: Notebook },
    { label: '元数据', path: '/metadata', icon: DataAnalysis },
    { label: '数据分层', path: '/layers', icon: Grid }
  ] },
  { key: 'dq', label: '数据质量', items: [
    { label: '数据质量', path: '/quality', icon: CircleCheck },
    { label: '数据标准', path: '/std', icon: Collection }
  ] },
  { key: 'sec', label: '安全中心', items: [
    { label: '安全管理', path: '/security', icon: Lock },
    { label: '用户管理', path: '/users', icon: User, admin: true }
  ] },
  { key: 'svc', label: '数据服务', items: [
    { label: '数据查询', path: '/query', icon: Search },
    { label: '数据报表', path: '/report', icon: Histogram }
  ] }
]

const visibleModules = computed<ModuleDef[]>(() =>
  modules
    .map(m => ({ ...m, items: m.items.filter(it => !it.admin || auth.isAdmin) }))
    .filter(m => m.items.length > 0))

const curModule = computed<ModuleDef>(() =>
  route.path === '/guide'
    ? { key: 'guide', label: '使用指南', items: [] }
    : (visibleModules.value.find(m => m.items.some(i => i.path === route.path)) || visibleModules.value[0]))
const initial = computed(() => (auth.user?.username || '?').slice(0, 1).toUpperCase())

function goModule(m: ModuleDef) {
  router.push(m.items[0].path)
}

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
</script>

<style scoped>
.shell { height: 100vh; display: flex; flex-direction: column; background: var(--sg-bg); }

.topbar {
  height: 52px; flex: none; display: flex; align-items: center; gap: 10px; padding: 0 14px;
  background: linear-gradient(90deg, #162036 0%, #0e1626 100%); color: #9fb0cb;
  border-bottom: 1px solid rgba(0, 0, 0, .25);
}
html.dark .topbar { background: linear-gradient(90deg, #101827 0%, #0b111d 100%); }
.brand { display: flex; align-items: center; gap: 8px; cursor: pointer; margin-right: 6px; flex: none; }
.logo {
  width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center;
  color: #fff; font-weight: 800; font-size: 12px; letter-spacing: .3px;
  background: linear-gradient(135deg, #4f8cff 0%, #22c1a4 100%);
  box-shadow: 0 3px 10px rgba(34, 140, 255, .35);
}
.bname { color: #fff; font-weight: 700; font-size: 14px; letter-spacing: .2px; }
.mtabs { display: flex; gap: 2px; min-width: 0; overflow-x: auto; scrollbar-width: none; }
.mtabs::-webkit-scrollbar { display: none; }
.mtab {
  border: none; background: transparent; color: #9fb0cb; font-size: 13px;
  padding: 7px 12px; border-radius: 8px; cursor: pointer; white-space: nowrap;
  transition: background .15s ease, color .15s ease;
}
.mtab:hover { color: #fff; background: rgba(255, 255, 255, .07); }
.mtab.on { color: #fff; font-weight: 600; background: rgba(109, 141, 255, .26); box-shadow: inset 0 0 0 1px rgba(140, 170, 255, .28); }
.spacer { flex: 1; }
.icon-btn { width: 30px; height: 30px; padding: 0; color: #9fb0cb; }
.icon-btn:hover { color: #fff; background: rgba(255, 255, 255, .08); }
.user { display: inline-flex; align-items: center; gap: 7px; cursor: pointer; padding: 3px 8px 3px 3px; border-radius: 999px; }
.user:hover { background: rgba(255, 255, 255, .08); }
.avatar { width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center; color: #fff; font-size: 12px; font-weight: 700; background: var(--sg-grad-primary); }
.user-name { font-size: 12.5px; color: #dbe4f0; }
.caret { color: #9fb0cb; }

.body { flex: 1; display: flex; min-height: 0; }
.aside {
  width: 196px; flex: none; display: flex; flex-direction: column; gap: 2px;
  padding: 10px 8px; background: var(--sg-panel); border-right: 1px solid var(--sg-line); overflow-y: auto;
}
.aside-title { font-size: 11px; letter-spacing: 1.2px; color: var(--sg-muted); padding: 6px 10px 8px; }
.navitem {
  display: flex; align-items: center; gap: 8px; width: 100%; border: none; background: transparent;
  color: var(--sg-text-2); font-size: 13px; padding: 8px 10px; border-radius: 9px; cursor: pointer; text-align: left;
}
.navitem:hover { background: var(--sg-primary-soft); color: var(--sg-primary); }
.navitem.on { background: var(--sg-primary-soft); color: var(--sg-primary); font-weight: 600; }
.aside-foot { margin-top: auto; display: flex; align-items: center; gap: 7px; padding: 10px 8px 4px; font-size: 11px; color: var(--sg-muted); }
.aside-foot i { width: 6px; height: 6px; border-radius: 50%; background: #38d6a4; box-shadow: 0 0 0 3px rgba(56, 214, 164, .18); }
.main {
  flex: 1; min-width: 0; overflow: auto;
  background:
    radial-gradient(1100px 380px at 100% -12%, rgba(59, 110, 246, .08), transparent 62%),
    radial-gradient(900px 320px at -10% 108%, rgba(18, 184, 134, .06), transparent 60%),
    var(--sg-bg);
}
</style>
