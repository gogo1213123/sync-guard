import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as Icons from '@element-plus/icons-vue'

import App from './App.vue'
import { router } from './router'
import './styles/global.css'

if (localStorage.getItem('sg-theme') === 'dark') {
  document.documentElement.classList.add('dark')
}

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })
for (const [k, v] of Object.entries(Icons)) app.component(k, v as any)
app.mount('#app')

// 右键：页面里没有专门功能的空白处不弹浏览器原生右键菜单（不然工作台等页面空白处会弹「返回 / 刷新 / 打印」）。
// 输入框 / 文本域 / 可编辑区 / 链接仍保留原生菜单，方便复制粘贴、新标签打开。
document.addEventListener('contextmenu', (ev) => {
  const el = ev.target as HTMLElement | null
  if (el && el.closest('input, textarea, [contenteditable="true"], a[href]')) return
  ev.preventDefault()
})
document.getElementById('app')!.dataset.mounted = '1'
