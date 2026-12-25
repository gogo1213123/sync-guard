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
  if (!res.ok) {
    const msg = (data as any).error
    if (msg) throw new Error(msg)
    // 404 且没有 error 字段 = 这个接口在当前后端进程里不存在（多半是改完后端没重启 run_web.py）
    if (res.status === 404) {
      throw new Error('请求失败 (404)：接口不存在 —— 后端进程可能还是旧代码，请重启 python run_web.py')
    }
    throw new Error(`请求失败 (${res.status})`)
  }
  return data as T
}