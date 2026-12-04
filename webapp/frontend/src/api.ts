export type Role = 'viewer' | 'operator' | 'admin'
export interface User { username: string; role: Role }

function csrf(): string {
  const m = document.cookie.match(/(?:^|;\s*)sg_csrf=([^;]+)/)
  return m ? decodeURIComponent(m[1]) : ''
}

interface Opts extends RequestInit { json?: unknown }

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const method = (opts.method || 'GET').toUpperCase()
  const headers: Record<string, string> = { ...(opts.headers as Record<string, string>) }
  if (opts.json !== undefined) headers['Content-Type'] = 'application/json'
  if (!['GET', 'HEAD'].includes(method)) headers['X-CSRF-Token'] = csrf()

  const res = await fetch('/api/v1' + path, {
    credentials: 'same-origin',
    method,
    headers,
    body: opts.json !== undefined ? JSON.stringify(opts.json) : opts.body
  })

  if (res.status === 401) {
    if (!path.startsWith('/auth/login')) window.location.href = '/app/login'
    throw new Error('未登录')
  }
  const data = res.status === 204 ? {} : await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as any).error || `请求失败 (${res.status})`)
  return data as T
}