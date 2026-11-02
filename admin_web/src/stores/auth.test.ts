import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { API_BASE, setUnauthorizedHandler, TOKEN_KEY } from '../api/client'
import { useAuthStore } from './auth'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response
}

describe('auth store', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.unstubAllGlobals()
    setUnauthorizedHandler(() => undefined)
  })

  it('管理员用户名密码登录成功后持久化 token，重建 store 仍可恢复', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        token: 'token-123',
        user: {
          id: 1,
          nickname: '管理员',
          role: 'admin',
          points_balance: 100,
          newapi_token_id: 9,
        },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const auth = useAuthStore()
    await auth.login({ username: 'admin', password: 'secret' })

    expect(auth.token).toBe('token-123')
    expect(auth.user?.nickname).toBe('管理员')
    expect(auth.isLoggedIn).toBe(true)
    expect(localStorage.getItem(TOKEN_KEY)).toBe('token-123')

    // 模拟刷新页面：新的 Pinia 实例从 localStorage 恢复 token。
    setActivePinia(createPinia())
    const restored = useAuthStore()
    expect(restored.token).toBe('token-123')
    expect(restored.user?.nickname).toBe('管理员')

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe(`${API_BASE}/admin/login`)
    expect(JSON.parse(String(init.body))).toEqual({
      username: 'admin',
      password: 'secret',
    })
    expect(JSON.parse(String(init.body))).not.toHaveProperty('machine_code')
  })

  it('退出登录清空 token 与用户信息', async () => {
    localStorage.setItem(TOKEN_KEY, 'token-123')
    localStorage.setItem(
      'admin_user',
      JSON.stringify({ id: 1, nickname: '管理员', role: 'admin', points_balance: 0 }),
    )

    const auth = useAuthStore()
    expect(auth.token).toBe('token-123')

    auth.logout()

    expect(auth.token).toBe('')
    expect(auth.user).toBeNull()
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    expect(localStorage.getItem('admin_user')).toBeNull()
  })

  it('登录失败时不写入 token，并保留后端中文提示', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: '管理员用户名或密码不正确' }, 401)),
    )

    const auth = useAuthStore()
    await expect(auth.login({ username: 'admin', password: 'wrong' })).rejects.toThrow(
      '管理员用户名或密码不正确',
    )

    expect(auth.token).toBe('')
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })

  it('账号被禁用时返回 403 中文提示', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: '账号已被禁用' }, 403)),
    )

    const auth = useAuthStore()
    await expect(auth.login({ username: 'admin', password: 'secret' })).rejects.toThrow(
      '账号已被禁用',
    )
    expect(auth.token).toBe('')
  })
})
