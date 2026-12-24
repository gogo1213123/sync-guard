import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from '@/stores/auth'
import Shell from '@/layouts/Shell.vue'
import { titleForPath } from '@/nav'

export const router = createRouter({
  history: createWebHistory('/app/'),
  routes: [
    { path: '/login', component: () => import('@/views/Login.vue'), meta: { public: true, title: '登录' } },
    {
      path: '/',
      component: Shell,
      children: [
        { path: '', name: 'dashboard', meta: { title: '首页' }, component: () => import('@/views/Dashboard.vue') },
        { path: 'more', name: 'more', meta: { title: '更多功能' }, component: () => import('@/views/More.vue') },
        { path: 'studio', name: 'studio', meta: { title: '开发工作台' }, component: () => import('@/views/Studio.vue') },
        { path: 'guide', name: 'guide', meta: { title: '使用指南' }, component: () => import('@/views/Guide.vue') },
        { path: 'users', name: 'users', meta: { title: '用户管理', adminOnly: true }, component: () => import('@/views/Users.vue') },
        { path: 'tasks', name: 'tasks', meta: { title: '任务队列' }, component: () => import('@/views/Tasks.vue') },
        { path: 'report', name: 'report', meta: { title: '数据报表' }, component: () => import('@/views/Report.vue') },
        { path: 'connections', name: 'connections', meta: { title: '数据连接' }, component: () => import('@/views/Connections.vue') },
        { path: 'jobs', name: 'jobs', meta: { title: '作业' }, component: () => import('@/views/Jobs.vue') },
        { path: 'runs', name: 'runs', meta: { title: '运行记录' }, component: () => import('@/views/Runs.vue') },
        { path: 'indicators', name: 'indicators', meta: { title: '指标开发' }, component: () => import('@/views/Indicators.vue') },
        { path: 'query', name: 'query', meta: { title: '数据查询' }, component: () => import('@/views/Query.vue') },
        { path: 'quality', name: 'quality', meta: { title: '数据质量' }, component: () => import('@/views/Quality.vue') },
        { path: 'std', name: 'std', meta: { title: '数据标准' }, component: () => import('@/views/Std.vue') },
        { path: 'catalog', name: 'catalog', meta: { title: '数据表' }, component: () => import('@/views/Catalog.vue') },
        { path: 'mapping', name: 'mapping', meta: { title: '字段映射' }, component: () => import('@/views/Mapping.vue') },
        { path: 'metadata', name: 'metadata', meta: { title: '元数据' }, component: () => import('@/views/Metadata.vue') },
        { path: 'layers', name: 'layers', meta: { title: '数据分层' }, component: () => import('@/views/Layers.vue') },
        { path: 'security', name: 'security', meta: { title: '安全管理' }, component: () => import('@/views/Security.vue') },
        { path: 'schedule', name: 'schedule', meta: { title: '作业调度' }, component: () => import('@/views/Schedule.vue') }
      ]
    },
    { path: '/:pathMatch(.*)*', redirect: '/' }
  ]
})

router.beforeEach(async (to) => {
  if (to.meta.public) return true
  const auth = useAuth()
  const user = await auth.load()
  if (!user) return { path: '/login', query: { next: to.fullPath } }
  if (to.meta.adminOnly === true && !auth.isAdmin) return { path: '/' }
  return true
})

router.afterEach((to) => {
  const title = titleForPath(to.path) || (typeof to.meta.title === 'string' ? to.meta.title : '')
  document.title = title ? `${title} · sync-guard` : 'sync-guard'
})
