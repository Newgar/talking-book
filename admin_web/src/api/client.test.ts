import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  API_BASE,
  request,
  setUnauthorizedHandler,
  TOKEN_KEY,
} from './client'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response
}

describe('request', () => {
  beforeEach(() => {
    localStorage.clear()
    setUnauthorizedHandler(() => undefined)
  })

  it('自动带上 Bearer token 并拼接 API 基地址', async () => {
    localStorage.setItem(TOKEN_KEY, 'abc123')
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ email: 'admin@example.com' }))
    vi.stubGlobal('fetch', fetchMock)

    const result = await request<{ email: string }>('/me')

    expect(result.email).toBe('admin@example.com')
    expect(fetchMock).toHaveBeenCalledTimes(1)

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe(`${API_BASE}/me`)
    expect(url).toBe('http://127.0.0.1:8000/api/v1/me')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer abc123')
  })

  it('POST JSON 时自动设置 Content-Type', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)

    await request('/admin/prices', {
      method: 'POST',
      body: JSON.stringify({ kind: 'image', unit: 'page', unit_price: 1 }),
    })

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
  })

  it('401 时清空 token 并触发跳转登录', async () => {
    localStorage.setItem(TOKEN_KEY, 'expired-token')
    const onUnauthorized = vi.fn()
    setUnauthorizedHandler(onUnauthorized)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ detail: '未授权' }, 401)))

    await expect(request('/me')).rejects.toMatchObject({ status: 401 })
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('非 2xx 抛出中文错误（后端英文 detail 也包装成中文）', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: 'Internal Server Error' }, 500)),
    )

    const error = await request('/admin/users').catch((err: unknown) => err)

    expect(error).toBeInstanceOf(ApiError)
    const apiError = error as ApiError
    expect(apiError.status).toBe(500)
    expect(apiError.message).toContain('服务器内部错误')
    expect(apiError.message).toMatch(/[\u4e00-\u9fa5]/)
  })

  it('保留后端返回的中文错误说明', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: '积分不足，无法创建任务' }, 402)),
    )

    await expect(request('/tasks')).rejects.toThrow('积分不足，无法创建任务')
  })

  it('网络异常时给出中文提示', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    await expect(request('/me')).rejects.toThrow('网络连接失败，请检查后端服务是否启动')
  })
})
