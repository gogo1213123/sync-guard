import { defineStore } from 'pinia'
import { api, type User } from '@/api'

export const useAuth = defineStore('auth', {
  state: () => ({ user: null as User | null, loaded: false }),
  getters: {
    isAdmin: (s) => s.user?.role === 'admin',
    canOperate: (s) => !!s.user && s.user.role !== 'viewer',
    displayName: (s) => (s.user ? `${s.user.username}（${s.user.role}）` : '')
  },
  actions: {
    async load() {
      if (this.loaded) return this.user
      try {
        const r = await api<{ user: User }>('/auth/me')
        this.user = r.user
      } catch {
        this.user = null
      }
      this.loaded = true
      return this.user
    },
    async login(username: string, password: string) {
      const r = await api<{ user: User }>('/auth/login', { method: 'POST', json: { username, password } })
      this.user = r.user
      this.loaded = true
      return r.user
    },
    async logout() {
      await api('/auth/logout', { method: 'POST', json: {} })
      this.user = null
      this.loaded = true
    }
  }
})