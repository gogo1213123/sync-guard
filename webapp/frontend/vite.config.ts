import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  base: '/app/',
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) }
  },
  build: {
    outDir: '../static/app',
    emptyOutDir: true
  },
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:5000' } }
  }
})