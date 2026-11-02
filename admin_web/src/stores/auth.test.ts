import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { setUnauthorizedHandler, TOKEN_KEY } from '../api/client'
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

  it('登录成功后 token 持久化到 localStorage，重建 store 仍可恢复', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        token: 'token-123',
        user: { id: 1, email: 'admin@example.com', role: 'admin', balance: 100 },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const auth = useAuthStore()
    await auth.login({ email: 'admin@example.com', password: 'secret' })

    expect(auth.token).toBe('token-123')
    expect(auth.user?.email).toBe('admin@example.com')
    expect(auth.isLoggedIn).toBe(true)
    expect(localStorage.getItem(TOKEN_KEY)).toBe('token-123')

    // 模拟刷新页面：新的 Pinia 实例从 localStorage 恢复 token。
    setActivePinia(createPinia())
    const restored = useAuthStore()
    expect(restored.token).toBe('token-123')
    expect(restored.user?.email).toBe('admin@example.com')

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(JSON.parse(String(init.body))).toMatchObject({
      email: 'admin@example.com',
      password: 'secret',
      machine_code: 'admin-web',
    })
  })

  it('退出登录清空 token 与用户信息', async () => {
    localStorage.setItem(TOKEN_KEY, 'token-123')
    localStorage.setItem('admin_user', JSON.stringify({ id: 1, email: 'a@b.c' }))

    const auth = useAuthStore()
    expect(auth.token).toBe('token-123')

    auth.logout()

    expect(auth.token).toBe('')
    expect(auth.user).toBeNull()
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    expect(localStorage.getItem('admin_user')).toBeNull()
  })

  it('登录失败时不写入 token', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: '邮箱或密码错误' }, 401)),
    )

    const auth = useAuthStore()
    await expect(auth.login({ email: 'a@b.c', password: 'wrong' })).rejects.toThrow(
      '邮箱或密码错误',
    )

    expect(auth.token).toBe('')
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })
})
