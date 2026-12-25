<template>
  <div class="shell">
    <aside class="sidebar" aria-label="主导航">
      <button type="button" class="brand" title="sync-guard" @click="go('/')">
        <span class="brand-logo">SG</span>
        <span class="brand-copy">
          <span class="brand-name">sync-guard</span>
          <span class="brand-sub">医疗数仓 ETL</span>
        </span>
      </button>

      <button type="button" class="run-btn" title="运行作业" @click="go('/jobs')">
        <el-icon :size="16"><VideoPlay /></el-icon>
        <span>运行作业</span>
      </button>

      <nav class="primary-nav" aria-label="模块导航">
        <button
          v-for="m in visibleModules"
          :key="m.key"
          type="button"
          class="primary-item"
          :class="{ active: activeModule?.key === m.key }"
          :title="m.label"
          :aria-current="activeModule?.key === m.key ? 'page' : undefined"
          @click="goModule(m)"
        >
          <span class="nav-icon"><el-icon :size="17"><component :is="m.icon" /></el-icon></span>
          <span class="nav-label">{{ m.label }}</span>
        </button>
      </nav>

      <div class="sidebar-foot">
        <button
          type="button"
          class="guide-link"
          :class="{ active: isGuide }"
          title="使用指南"
          :aria-current="isGuide ? 'page' : undefined"
          @click="go('/guide')"
        >
          <el-icon :size="16"><QuestionFilled /></el-icon>
          <span>使用指南</span>
        </button>

        <div class="foot-meta">
          <span class="deploy" title="本地部署 · 127.0.0.1">
            <i class="deploy-dot" />
            <span class="deploy-text">本地部署 · 127.0.0.1</span>
          </span>
          <el-tooltip :content="dark ? '切到浅色' : '切到深色'" placement="top">
            <button
              type="button"
              class="theme-btn"
              :aria-label="dark ? '切到浅色主题' : '切到深色主题'"
              @click="toggleTheme"
            >
              <el-icon :size="16"><Sunny v-if="dark" /><Moon v-else /></el-icon>
            </button>
          </el-tooltip>
        </div>
      </div>
    </aside>

    <section class="workspace">
      <header class="topbar">
        <nav class="breadcrumb" aria-label="面包屑">
          <template v-if="isHome">
            <span class="crumb-current">首页</span>
          </template>
          <template v-else-if="isGuide">
            <span class="crumb-current">使用指南</span>
          </template>
          <template v-else-if="isMoreHub">
            <span class="crumb-current">更多功能</span>
          </template>
          <template v-else-if="activeModule">
            <button type="button" class="crumb-link" @click="goModule(activeModule)">{{ activeModule.label }}</button>
            <el-icon class="crumb-sep" :size="12"><ArrowRight /></el-icon>
            <span class="crumb-current">{{ pageTitle }}</span>
          </template>
          <template v-else>
            <span class="crumb-current">{{ pageTitle || '页面' }}</span>
          </template>
        </nav>

        <div class="top-actions">
          <button ref="searchTrigger" type="button" class="search-trigger" aria-label="搜索页面" @click="openSearch">
            <el-icon :size="16"><Search /></el-icon>
            <span class="search-text">搜索页面…</span>
            <kbd class="search-kbd">Ctrl K</kbd>
          </button>

          <el-tooltip content="使用指南" placement="bottom">
            <button type="button" class="icon-btn" aria-label="使用指南" @click="go('/guide')">
              <el-icon :size="17"><QuestionFilled /></el-icon>
            </button>
          </el-tooltip>

          <el-dropdown trigger="click" @command="onUserCommand">
            <button type="button" class="user-chip" aria-label="账号菜单">
              <span class="avatar">{{ initial }}</span>
              <span class="user-copy">
                <span class="user-name">{{ auth.user?.username || '未登录' }}</span>
                <span class="user-role">{{ roleText }}</span>
              </span>
              <el-icon class="user-caret" :size="12"><ArrowDown /></el-icon>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>
                  <span class="dd-user">{{ auth.user?.username || '-' }} · {{ roleText }}</span>
                </el-dropdown-item>
                <el-dropdown-item divided command="logout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <div v-if="serverStale" class="stale-banner" role="alert">
        <el-icon :size="15"><WarningFilled /></el-icon>
        <span>
          服务端进程还是旧代码（v{{ serverStale.server }}），前端已经是 v{{ serverStale.client }}：
          后端改完必须重启 <code>python run_web.py</code>，否则新加的接口会 404。
        </span>
        <el-button size="small" text type="danger" @click="reloadPage">刷新页面</el-button>
      </div>

      <div v-if="showSubTabs && activeModule" class="subtabs-bar">
        <nav class="subtabs" aria-label="模块页面">
          <button
            v-for="it in activeModule.items"
            :key="it.path"
            type="button"
            class="subtab"
            :class="{ active: route.path === it.path }"
            :aria-current="route.path === it.path ? 'page' : undefined"
            @click="go(it.path)"
          >
            {{ it.label }}
          </button>
        </nav>
      </div>

      <main class="main">
        <router-view />
      </main>
    </section>

    <Teleport to="body">
      <Transition name="palette-fade">
        <div v-if="searchOpen" class="palette-overlay" role="presentation" @mousedown.self="closeSearch">
          <div class="palette" role="dialog" aria-modal="true" aria-label="搜索页面" @keydown="onPaletteKeydown">
            <div class="palette-head">
              <el-icon class="palette-search-ic" :size="19"><Search /></el-icon>
              <input
                ref="searchInput"
                v-model="searchQuery"
                class="palette-input"
                type="text"
                placeholder="搜索页面、模块或关键词…"
                autocomplete="off"
                spellcheck="false"
                aria-label="搜索页面"
              />
              <button v-if="searchQuery" type="button" class="palette-clear" aria-label="清空搜索" @click="clearSearch">
                <el-icon :size="14"><Close /></el-icon>
              </button>
              <kbd class="palette-esc">Esc</kbd>
            </div>

            <div class="palette-body">
              <div class="palette-section-head">
                <span>{{ paletteTitle }}</span>
                <span v-if="searchQuery.trim() && paletteItems.length" class="palette-count">{{ paletteItems.length }} 个结果</span>
              </div>

              <div v-if="paletteItems.length" class="palette-list">
                <button
                  v-for="(item, idx) in paletteItems"
                  :key="item.path"
                  type="button"
                  class="palette-item"
                  :class="{ active: idx === activeIndex }"
                  :aria-selected="idx === activeIndex"
                  @mouseenter="activeIndex = idx"
                  @click="openPage(item.path)"
                >
                  <span class="palette-item-icon">
                    <el-icon :size="16"><component :is="pageIcon(item.path)" /></el-icon>
                  </span>
                  <span class="palette-item-copy">
                    <span class="palette-item-title">{{ item.label }}</span>
                    <span class="palette-item-sub">
                      {{ item.groupLabel || item.moduleLabel }}
                      <template v-if="item.keywords.length"> · {{ item.keywords.slice(0, 3).join(' / ') }}</template>
                    </span>
                  </span>
                  <span v-if="item.recent && item.ts" class="palette-time">{{ formatRecent(item.ts) }}</span>
                  <el-icon class="palette-go" :size="14"><ArrowRight /></el-icon>
                </button>
              </div>

              <div v-else class="palette-empty">
                <span class="palette-empty-ic"><el-icon :size="19"><Search /></el-icon></span>
                <b>没有找到匹配的页面</b>
                <span>试试「字段映射」「对账」「血缘」「cron」</span>
              </div>
            </div>

            <div class="palette-foot">
              <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
              <span><kbd>↵</kbd> 打开</span>
              <span><kbd>Esc</kbd> 关闭</span>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>
<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowDown,
  ArrowRight,
  Close,
  Moon,
  QuestionFilled,
  Search,
  Sunny,
  VideoPlay,
  WarningFilled
} from '@element-plus/icons-vue'
import {
  PAGE_KEYWORDS,
  flatPages,
  itemForPath,
  moduleForPath,
  modules,
  titleForPath,
  type ModuleDef,
  type PageEntry
} from '@/nav'
import { useAuth } from '@/stores/auth'

interface RecentPage {
  path: string
  label: string
  moduleLabel: string
  ts: number
}

interface PaletteEntry extends PageEntry {
  ts?: number
  recent?: boolean
}

const RECENT_STORAGE_KEY = 'sg-recent-pages'
const RECENT_LIMIT = 6

const router = useRouter()
const route = useRoute()
const auth = useAuth()

const dark = ref(document.documentElement.classList.contains('dark'))
const searchOpen = ref(false)
const searchQuery = ref('')
const activeIndex = ref(0)
const searchInput = ref<HTMLInputElement | null>(null)
const searchTrigger = ref<HTMLButtonElement | null>(null)
const recentEntries = ref<RecentPage[]>(readRecentPages())

const isHome = computed(() => route.path === '/')
const isGuide = computed(() => route.path === '/guide')
const isMoreHub = computed(() => route.path === '/more')
const pageTitle = computed(() => titleForPath(route.path) || '页面')

const visibleModules = computed<ModuleDef[]>(() =>
  modules
    .filter(m => !m.admin || auth.isAdmin)
    .map(m => ({ ...m, items: m.items.filter(it => !it.admin || auth.isAdmin) }))
    .filter(m => m.items.length > 0)
)

const activeModule = computed<ModuleDef | undefined>(() => {
  const base = moduleForPath(route.path)
  if (!base) return undefined
  return visibleModules.value.find(m => m.key === base.key)
})

const showSubTabs = computed(() => {
  const key = activeModule.value?.key
  return (key === 'sync' || key === 'asset') && (activeModule.value?.items.length ?? 0) > 1
})

const visiblePages = computed<PageEntry[]>(() => [
  ...flatPages(auth.isAdmin),
  {
    path: '/guide',
    label: '使用指南',
    moduleKey: 'help',
    moduleLabel: '帮助',
    keywords: [...(PAGE_KEYWORDS['/guide'] ?? [])]
  }
])
const visiblePageMap = computed(() => new Map(visiblePages.value.map(page => [page.path, page])))

const recentPages = computed<PaletteEntry[]>(() => {
  const map = visiblePageMap.value
  const seen = new Set<string>()
  const out: PaletteEntry[] = []
  for (const recent of [...recentEntries.value].sort((a, b) => b.ts - a.ts)) {
    if (seen.has(recent.path)) continue
    const page = map.get(recent.path)
    if (!page) continue
    seen.add(recent.path)
    out.push({ ...page, ts: recent.ts, recent: true })
    if (out.length >= RECENT_LIMIT) break
  }
  return out
})

const queryText = computed(() => searchQuery.value.trim().toLowerCase())

function searchScore(page: PageEntry, tokens: string[]): number {
  const label = page.label.toLowerCase()
  const moduleLabel = page.moduleLabel.toLowerCase()
  const keywords = page.keywords.map(keyword => keyword.toLowerCase())
  let score = 0
  for (const token of tokens) {
    if (label === token) score += 120
    else if (label.startsWith(token)) score += 90
    else if (label.includes(token)) score += 70
    else if (moduleLabel.includes(token)) score += 50
    else if (keywords.some(keyword => keyword === token)) score += 40
    else if (keywords.some(keyword => keyword.startsWith(token))) score += 30
    else if (keywords.some(keyword => keyword.includes(token))) score += 20
    else if ([label, moduleLabel, ...keywords].join(' ').includes(token)) score += 10
    else return -1
  }
  return score
}

const matchingPages = computed<PaletteEntry[]>(() => {
  if (!queryText.value) return []
  const tokens = queryText.value.split(/\s+/).filter(Boolean)
  return visiblePages.value
    .map(page => ({ page, score: searchScore(page, tokens) }))
    .filter(entry => entry.score >= 0)
    .sort((a, b) => b.score - a.score)
    .map(({ page }) => ({ ...page }))
})

const paletteItems = computed<PaletteEntry[]>(() => {
  if (queryText.value) return matchingPages.value
  return recentPages.value.length ? recentPages.value : visiblePages.value.map(page => ({ ...page }))
})

const paletteTitle = computed(() => {
  if (queryText.value) return '搜索结果'
  return recentPages.value.length ? '最近访问' : '全部页面'
})

const initial = computed(() => (auth.user?.username || '?').slice(0, 1).toUpperCase())

const roleText = computed(() => {
  const role = auth.user?.role
  if (role === 'admin') return '管理员'
  if (role === 'operator') return '操作员'
  if (role === 'viewer') return '只读'
  return role || ''
})

function go(path: string) {
  if (route.path !== path) router.push(path)
}

function goModule(m: ModuleDef) {
  const first = m.items[0]
  if (first) go(first.path)
}

function toggleTheme() {
  dark.value = !dark.value
  document.documentElement.classList.toggle('dark', dark.value)
  try {
    localStorage.setItem('sg-theme', dark.value ? 'dark' : 'light')
  } catch {
    // localStorage may be unavailable in hardened browser contexts
  }
}

async function onUserCommand(command: string | number | object) {
  if (command === 'logout') {
    try {
      localStorage.removeItem(RECENT_STORAGE_KEY)
    } catch {
      // ignore storage failures
    }
    recentEntries.value = []
    await auth.logout()
    await router.push('/login')
  }
}

function pageIcon(path: string) {
  if (path === '/guide') return QuestionFilled
  return itemForPath(path)?.icon ?? Search
}

function normalizeRecent(raw: unknown): RecentPage | null {
  if (!raw || typeof raw !== 'object') return null
  const item = raw as Record<string, unknown>
  if (
    typeof item.path !== 'string' ||
    typeof item.label !== 'string' ||
    typeof item.moduleLabel !== 'string' ||
    typeof item.ts !== 'number' ||
    !Number.isFinite(item.ts)
  ) {
    return null
  }
  return { path: item.path, label: item.label, moduleLabel: item.moduleLabel, ts: item.ts }
}

function readRecentPages(): RecentPage[] {
  try {
    const raw = localStorage.getItem(RECENT_STORAGE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .map(normalizeRecent)
      .filter((item): item is RecentPage => item !== null)
      .slice(0, RECENT_LIMIT)
  } catch {
    return []
  }
}

function trackCurrentPage() {
  if (!auth.user) return
  const path = route.path
  if (path === '/login' || path === '/guide') return
  const page = visiblePageMap.value.get(path)
  if (!page) return
  const entry: RecentPage = {
    path: page.path,
    label: page.label,
    moduleLabel: page.groupLabel || page.moduleLabel,
    ts: Date.now()
  }
  const next = [entry, ...recentEntries.value.filter(recent => recent.path !== page.path)].slice(0, RECENT_LIMIT)
  recentEntries.value = next
  try {
    localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(next))
  } catch {
    // ignore storage write failures
  }
}

function refreshRecentPages() {
  recentEntries.value = readRecentPages()
}

async function openSearch() {
  refreshRecentPages()
  searchQuery.value = ''
  activeIndex.value = 0
  searchOpen.value = true
  await nextTick()
  searchInput.value?.focus()
}

function closeSearch() {
  if (!searchOpen.value) return
  searchOpen.value = false
  nextTick(() => searchTrigger.value?.focus())
}

function clearSearch() {
  searchQuery.value = ''
  activeIndex.value = 0
  nextTick(() => searchInput.value?.focus())
}

function openPage(path: string) {
  closeSearch()
  go(path)
}

function onPaletteKeydown(event: KeyboardEvent) {
  const count = paletteItems.value.length
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (count) activeIndex.value = (activeIndex.value + 1) % count
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (count) activeIndex.value = (activeIndex.value - 1 + count) % count
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const item = paletteItems.value[activeIndex.value] ?? paletteItems.value[0]
    if (item) openPage(item.path)
  } else if (event.key === 'Escape') {
    event.preventDefault()
    closeSearch()
  }
}

function onGlobalKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (searchOpen.value) closeSearch()
    else void openSearch()
    return
  }
  if (searchOpen.value && event.key === 'Escape') {
    event.preventDefault()
    closeSearch()
  }
}

function formatRecent(ts: number) {
  const diff = Math.max(0, Date.now() - ts)
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  const d = new Date(ts)
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  const now = new Date()
  if (d.toDateString() === now.toDateString()) return `今天 ${hh}:${mm}`
  return `${d.getMonth() + 1}-${d.getDate()} ${hh}:${mm}`
}

watch(searchQuery, () => {
  activeIndex.value = 0
})

watch(paletteItems, items => {
  if (activeIndex.value >= items.length) activeIndex.value = 0
})

watch(
  [() => route.path, () => auth.isAdmin],
  () => trackCurrentPage(),
  { immediate: true }
)

// 前端构建时的版本（vite define） vs 后端进程 /healthz 报的版本：不一致说明后端没重启
const serverStale = ref<{ server: string; client: string } | null>(null)

async function checkServerVersion() {
  try {
    const res = await fetch('/healthz', { cache: 'no-store' })
    if (!res.ok) return
    const data = await res.json()
    const server = String(data?.version || '')
    if (server && server !== __APP_VERSION__) {
      serverStale.value = { server, client: __APP_VERSION__ }
    }
  } catch {
    // 拿不到版本就不提示，别打扰正常使用
  }
}

function reloadPage() {
  window.location.reload()
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeydown)
  void checkServerVersion()
})

onUnmounted(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
})
</script>
<style scoped>
.shell {
  --shell-topbar-h: 56px;
  --shell-subtabs-h: 42px;
  height: 100vh;
  display: flex;
  overflow: hidden;
  background: var(--sg-bg);
  color: var(--sg-text);
}

.sidebar {
  width: 232px;
  flex: none;
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--sg-panel);
  border-right: 1px solid var(--sg-line);
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 17px 16px 13px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.brand-logo {
  width: 34px;
  height: 34px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 10px;
  background: var(--sg-grad-primary);
  color: #fff;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: .5px;
  box-shadow: 0 4px 10px rgba(59, 110, 246, .18);
  transition: box-shadow .15s ease;
}

.brand:hover .brand-logo {
  box-shadow: 0 5px 14px rgba(59, 110, 246, .28);
}

.brand-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}

.brand-name {
  color: var(--sg-text);
  font-size: 14.5px;
  font-weight: 700;
  letter-spacing: .1px;
}

.brand-sub {
  margin-top: 3px;
  color: var(--sg-muted);
  font-size: 11px;
  letter-spacing: .2px;
}

.run-btn {
  height: 38px;
  flex: none;
  margin: 2px 12px 16px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  border: 0;
  border-radius: 10px;
  background: var(--sg-grad-primary);
  color: #fff;
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 5px 14px rgba(59, 110, 246, .18);
  transition: transform .15s ease, box-shadow .15s ease, filter .15s ease;
}

.run-btn:hover {
  filter: brightness(1.04);
  box-shadow: 0 7px 18px rgba(59, 110, 246, .24);
}

.run-btn:active {
  transform: translateY(1px);
}

.primary-nav {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 0 10px;
  overflow-y: auto;
}

.primary-item {
  width: 100%;
  height: 42px;
  padding: 0 10px;
  display: flex;
  align-items: center;
  gap: 10px;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: var(--sg-text-2);
  font: inherit;
  font-size: 13.5px;
  text-align: left;
  white-space: nowrap;
  cursor: pointer;
  transition: background .15s ease, color .15s ease;
}

.primary-item:hover {
  background: var(--sg-bg-soft);
  color: var(--sg-text);
}

.primary-item.active {
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
  font-weight: 600;
}

.nav-icon {
  width: 28px;
  height: 28px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--sg-bg-soft);
  color: var(--sg-muted);
  transition: background .15s ease, color .15s ease;
}

.primary-item:hover .nav-icon {
  color: var(--sg-primary);
}

.primary-item.active .nav-icon {
  background: var(--sg-grad-primary);
  color: #fff;
}

.nav-label {
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar-foot {
  flex: none;
  margin-top: auto;
  padding: 10px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 9px;
  border-top: 1px solid var(--sg-line);
}

.guide-link {
  width: 100%;
  height: 34px;
  padding: 0 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--sg-muted);
  font: inherit;
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
  transition: background .15s ease, color .15s ease;
}

.guide-link:hover {
  background: var(--sg-bg-soft);
  color: var(--sg-text);
}

.guide-link.active {
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
  font-weight: 600;
}

.foot-meta {
  padding: 0 2px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.deploy {
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--sg-muted);
  font-size: 11px;
  white-space: nowrap;
}

.deploy-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--sg-accent);
  box-shadow: 0 0 0 3px var(--sg-accent-soft);
}

.deploy-text {
  overflow: hidden;
  text-overflow: ellipsis;
}

.theme-btn,
.icon-btn {
  width: 30px;
  height: 30px;
  flex: none;
  padding: 0;
  display: inline-grid;
  place-items: center;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--sg-muted);
  cursor: pointer;
  transition: background .15s ease, color .15s ease;
}

.theme-btn:hover,
.icon-btn:hover {
  background: var(--sg-bg-soft);
  color: var(--sg-text);
}

.stale-banner {
  flex: none; display: flex; align-items: center; gap: 8px;
  padding: 7px 22px; font-size: 12.5px; line-height: 1.5;
  color: var(--el-color-danger); background: var(--el-color-danger-light-9, #fef0f0);
  border-bottom: 1px solid var(--el-color-danger-light-7, #fab6b6);
}
.stale-banner code { font-family: var(--sg-mono, monospace); font-size: 12px; }

.workspace {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--sg-bg);
}

.topbar {
  height: var(--shell-topbar-h);
  flex: none;
  padding: 0 22px;
  display: flex;
  align-items: center;
  gap: 16px;
  background: var(--sg-panel);
  border-bottom: 1px solid var(--sg-line);
}

.breadcrumb {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--sg-muted);
  font-size: 13.5px;
}

.crumb-link {
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: var(--sg-muted);
  font: inherit;
  white-space: nowrap;
  cursor: pointer;
}

.crumb-link:hover {
  color: var(--sg-primary);
}

.crumb-sep {
  flex: none;
  color: var(--sg-line-strong);
}

.crumb-current {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-text);
  font-weight: 600;
}

.top-actions {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
}

.search-trigger {
  width: 280px;
  height: 34px;
  padding: 0 9px 0 11px;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--sg-line);
  border-radius: 9px;
  background: var(--sg-panel-2);
  color: var(--sg-muted);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: border-color .15s ease, background .15s ease, color .15s ease;
}

.search-trigger:hover {
  border-color: var(--sg-line-strong);
  background: var(--sg-bg-soft);
  color: var(--sg-text-2);
}

.search-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: left;
}

.search-kbd {
  flex: none;
}

kbd {
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--sg-line);
  border-radius: 5px;
  background: var(--sg-panel);
  color: var(--sg-muted);
  font-family: ui-monospace, Consolas, monospace;
  font-size: 10.5px;
  line-height: 1;
  white-space: nowrap;
  box-shadow: 0 1px 0 rgba(22, 36, 59, .05);
}

.user-chip {
  height: 36px;
  padding: 3px 8px 3px 4px;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--sg-text);
  font: inherit;
  cursor: pointer;
  transition: background .15s ease, border-color .15s ease;
}

.user-chip:hover {
  background: var(--sg-bg-soft);
  border-color: var(--sg-line);
}

.avatar {
  width: 28px;
  height: 28px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: var(--sg-grad-primary);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
}

.user-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  text-align: left;
}

.user-name {
  max-width: 130px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  font-weight: 600;
}

.user-role {
  margin-top: 1px;
  color: var(--sg-muted);
  font-size: 10.5px;
}

.user-caret {
  flex: none;
  color: var(--sg-muted);
}

.dd-user {
  color: var(--sg-muted);
  font-size: 12px;
}

.subtabs-bar {
  height: var(--shell-subtabs-h);
  flex: none;
  padding: 0 28px;
  display: flex;
  align-items: stretch;
  background: var(--sg-panel);
  border-bottom: 1px solid var(--sg-line);
  overflow: hidden;
}

.subtabs {
  min-width: 0;
  display: flex;
  align-items: stretch;
  gap: 4px;
  overflow-x: auto;
  scrollbar-width: none;
}

.subtabs::-webkit-scrollbar {
  display: none;
}

.subtab {
  position: relative;
  flex: none;
  padding: 0 10px;
  border: 0;
  background: transparent;
  color: var(--sg-muted);
  font: inherit;
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
  transition: color .15s ease;
}

.subtab:hover {
  color: var(--sg-text);
}

.subtab.active {
  color: var(--sg-primary);
  font-weight: 600;
}

.subtab.active::after {
  content: '';
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 0;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background: var(--sg-primary);
}

.main {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  background:
    radial-gradient(1000px 320px at 100% -12%, var(--sg-primary-soft), transparent 66%),
    var(--sg-bg);
}

.main :deep(.studio) {
  height: 100% !important;
  min-height: 0;
}
.palette-overlay {
  position: fixed;
  inset: 0;
  z-index: 3000;
  padding: 12vh 16px 24px;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  background: rgba(10, 16, 28, .42);
  backdrop-filter: blur(3px);
}

.palette {
  width: min(640px, 100%);
  max-height: min(580px, 76vh);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--sg-panel);
  border: 1px solid var(--sg-line);
  border-radius: 16px;
  box-shadow: 0 24px 64px rgba(10, 18, 34, .28), 0 4px 14px rgba(10, 18, 34, .10);
}

html.dark .palette {
  box-shadow: 0 24px 64px rgba(0, 0, 0, .55), 0 4px 14px rgba(0, 0, 0, .30);
}

.palette-head {
  flex: none;
  padding: 13px 15px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--sg-line);
}

.palette-search-ic {
  flex: none;
  color: var(--sg-muted);
}

.palette-input {
  flex: 1;
  min-width: 0;
  height: 28px;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--sg-text);
  font: inherit;
  font-size: 14.5px;
}

.palette-input::placeholder {
  color: var(--sg-muted);
}

.palette-clear {
  width: 24px;
  height: 24px;
  flex: none;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--sg-muted);
  cursor: pointer;
}

.palette-clear:hover {
  background: var(--sg-bg-soft);
  color: var(--sg-text);
}

.palette-esc {
  flex: none;
}

.palette-body {
  flex: 1;
  min-height: 0;
  padding: 8px;
  overflow-y: auto;
}

.palette-section-head {
  padding: 5px 8px 7px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--sg-muted);
  font-size: 11.5px;
  letter-spacing: .2px;
}

.palette-count {
  font-variant-numeric: tabular-nums;
}

.palette-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.palette-item {
  width: 100%;
  padding: 8px 9px;
  display: flex;
  align-items: center;
  gap: 10px;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: var(--sg-text);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.palette-item:hover {
  background: var(--sg-bg-soft);
}

.palette-item.active {
  background: var(--sg-primary-soft);
}

.palette-item-icon {
  width: 30px;
  height: 30px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--sg-bg-soft);
  color: var(--sg-muted);
}

.palette-item.active .palette-item-icon {
  background: var(--sg-grad-primary);
  color: #fff;
}

.palette-item-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.palette-item-title {
  color: var(--sg-text);
  font-size: 13px;
  font-weight: 600;
}

.palette-item-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-muted);
  font-size: 11.5px;
}

.palette-time {
  flex: none;
  color: var(--sg-muted);
  font-size: 11px;
  white-space: nowrap;
}

.palette-go {
  flex: none;
  color: var(--sg-muted);
  opacity: .45;
  transition: opacity .15s ease, transform .15s ease;
}

.palette-item.active .palette-go {
  color: var(--sg-primary);
  opacity: 1;
  transform: translateX(2px);
}

.palette-empty {
  padding: 42px 16px 48px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  color: var(--sg-muted);
  font-size: 12.5px;
  text-align: center;
}

.palette-empty-ic {
  width: 42px;
  height: 42px;
  margin-bottom: 2px;
  display: grid;
  place-items: center;
  border-radius: 12px;
  background: var(--sg-bg-soft);
  color: var(--sg-muted);
}

.palette-empty b {
  color: var(--sg-text);
  font-size: 13px;
}

.palette-foot {
  flex: none;
  padding: 9px 15px;
  display: flex;
  align-items: center;
  gap: 14px;
  border-top: 1px solid var(--sg-line);
  background: var(--sg-panel-2);
  color: var(--sg-muted);
  font-size: 11px;
}

.palette-foot span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.palette-foot kbd {
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  font-size: 10px;
}

.palette-fade-enter-active,
.palette-fade-leave-active {
  transition: opacity .16s ease;
}

.palette-fade-enter-active .palette,
.palette-fade-leave-active .palette {
  transition: transform .16s ease, opacity .16s ease;
}

.palette-fade-enter-from,
.palette-fade-leave-to {
  opacity: 0;
}

.palette-fade-enter-from .palette,
.palette-fade-leave-to .palette {
  transform: translateY(-8px) scale(.985);
  opacity: 0;
}

.brand:focus-visible,
.run-btn:focus-visible,
.primary-item:focus-visible,
.guide-link:focus-visible,
.theme-btn:focus-visible,
.icon-btn:focus-visible,
.search-trigger:focus-visible,
.user-chip:focus-visible,
.crumb-link:focus-visible,
.subtab:focus-visible,
.palette-clear:focus-visible,
.palette-item:focus-visible {
  outline: 2px solid var(--sg-primary);
  outline-offset: 2px;
}

@media (max-width: 1180px) {
  .search-trigger {
    width: 220px;
  }

  .user-name {
    max-width: 100px;
  }
}

@media (max-width: 1020px) {
  .search-kbd {
    display: none;
  }

  .user-copy {
    display: none;
  }
}

@media (max-width: 900px) {
  .sidebar {
    width: 68px;
  }

  .brand {
    justify-content: center;
    padding: 15px 0 12px;
  }

  .brand-copy {
    display: none;
  }

  .run-btn {
    width: 38px;
    height: 38px;
    margin: 2px auto 14px;
    padding: 0;
  }

  .run-btn span {
    display: none;
  }

  .primary-nav {
    padding: 0 9px;
    align-items: center;
  }

  .primary-item {
    width: 42px;
    padding: 0;
    justify-content: center;
  }

  .nav-label {
    display: none;
  }

  .nav-icon {
    width: 30px;
    height: 30px;
  }

  .sidebar-foot {
    padding: 10px 8px 12px;
    align-items: center;
    gap: 8px;
  }

  .guide-link {
    width: 38px;
    height: 34px;
    padding: 0;
    justify-content: center;
  }

  .guide-link span {
    display: none;
  }

  .foot-meta {
    flex-direction: column;
    gap: 6px;
    padding: 0;
  }

  .deploy-text {
    display: none;
  }

  .topbar {
    padding: 0 16px;
    gap: 10px;
  }

  .search-trigger {
    width: 200px;
  }

  .subtabs-bar {
    padding: 0 16px;
  }
}

@media (max-width: 720px) {
  .topbar {
    padding: 0 12px;
  }

  .search-trigger {
    width: 34px;
    padding: 0;
    justify-content: center;
  }

  .search-text,
  .search-kbd {
    display: none;
  }

  .subtabs-bar {
    padding: 0 12px;
  }

  .palette-overlay {
    padding-top: 8vh;
  }
}
</style>
