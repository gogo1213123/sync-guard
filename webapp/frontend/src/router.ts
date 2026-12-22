import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from '@/stores/auth'
import Shell from '@/layouts/Shell.vue'

export const router = createRouter({
  history: createWebHistory('/app/'),
  routes: [
    { path: '/login', component: () => import('@/views/Login.vue'), meta: { public: true } },
    {
      path: '/',
      component: Shell,
      children: [
        { path: '', name: 'dashboard', component: () => import('@/views/Dashboard.vue') },
        { path: 'connections', name: 'connections', component: () => import('@/views/Connections.vue') },
        { path: 'jobs', name: 'jobs', component: () => import('@/views/Jobs.vue') },
        { path: 'runs', name: 'runs', component: () => import('@/views/Runs.vue') },
        { path: 'indicators', name: 'indicators', component: () => import('@/views/Indicators.vue') },
        { path: 'query', name: 'query', component: () => import('@/views/Query.vue') },
        { path: 'quality', name: 'quality', component: () => import('@/views/Quality.vue') },
        { path: 'std', name: 'std', component: () => import('@/views/Std.vue') },
        { path: 'catalog', name: 'catalog', component: () => import('@/views/Catalog.vue') },
        { path: 'mapping', name: 'mapping', component: () => import('@/views/Mapping.vue') },
        { path: 'metadata', name: 'metadata', component: () => import('@/views/Metadata.vue') },
        { path: 'layers', name: 'layers', component: () => import('@/views/Layers.vue') },
        { path: 'security', name: 'security', component: () => import('@/views/Security.vue') },
        { path: 'schedule', name: 'schedule', component: () => import('@/views/Schedule.vue') }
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
  return true
})