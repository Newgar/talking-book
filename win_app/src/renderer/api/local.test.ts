import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocalApiError, local, resolveLocalToken, toChineseError } from './local'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body))
  } as unknown as Response
}

function setBridge(token: string, baseUrl = 'http://127.0.0.1:8765'): void {
  Object.defineProperty(window, 'api', {
    configurable: true,
    writable: true,
    value: {
      local: {
        get: vi.fn(),
        post: vi.fn(),
        put: vi.fn(),
        del: vi.fn()
      },
      meta: {
        version: '0.1.0',
        mode: 'dev',
        localBaseUrl: baseUrl,
        token
      }
    }
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(window, 'api')
  Reflect.deleteProperty(window, '__LOCAL_TOKEN__')
  Reflect.deleteProperty(window, '__LOCAL_BASE_URL__')
})

describe('local api token', () => {
  it('自动带上 preload 注入的 X-Local-Token', async () => {
    const token = 'test-token-1234567890'
    setBridge(token)
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse([{ id: 'book-1' }]))
    vi.stubGlobal('fetch', fetchMock)

    const result = await local.get('/projects')

    expect(result).toEqual([{ id: 'book-1' }])
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects')
    expect(init?.method).toBe('GET')
    const headers = init?.headers as Record<string, string>
    expect(headers['X-Local-Token']).toBe(token)
  })

  it('没有 preload 时回落到 window.__LOCAL_TOKEN__ 注入', async () => {
    Reflect.deleteProperty(window, 'api')
    window.__LOCAL_TOKEN__ = 'injected-token-0987654321'
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse([]))
    vi.stubGlobal('fetch', fetchMock)

    expect(resolveLocalToken()).toBe('injected-token-0987654321')
    await local.get('/characters')

    const [, init] = fetchMock.mock.calls[0]
    expect((init?.headers as Record<string, string>)['X-Local-Token']).toBe(
      'injected-token-0987654321'
    )
  })

  it('POST 请求带 token 与 JSON 请求体', async () => {
    setBridge('post-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ id: 'new-book' }, 201))
    vi.stubGlobal('fetch', fetchMock)

    await local.post('/projects', { title_cn: '测试绘本', page_count: 8 })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects')
    expect(init?.method).toBe('POST')
    expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json')
    expect(init?.body).toBe(JSON.stringify({ title_cn: '测试绘本', page_count: 8 }))
  })
})

describe('local api errors', () => {
  it('把后端 detail 原样转成中文提示', async () => {
    setBridge('error-token-1234567890')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(
        jsonResponse({ detail: '页数必须在 3–30 之间' }, 400)
      )
    )

    await expect(local.post('/projects', { page_count: 2 })).rejects.toThrow(
      '页数必须在 3–30 之间'
    )
  })

  it('401 给出令牌相关的中文提示', async () => {
    setBridge('bad-token-1234567890')
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({}, 401)))

    await expect(local.get('/projects')).rejects.toThrow(
      '本地访问令牌无效或缺失，请重启应用'
    )
  })

  it('网络失败转成中文并保持 LocalApiError 类型', async () => {
    // 浏览器直接调试场景：没有 preload，不能回落到 IPC。
    Reflect.deleteProperty(window, 'api')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockRejectedValue(new TypeError('Failed to fetch'))
    )

    try {
      await local.get('/projects')
      throw new Error('should throw')
    } catch (error) {
      expect(error).toBeInstanceOf(LocalApiError)
      expect((error as Error).message).toContain('无法连接本地服务')
      expect(toChineseError(error)).toContain('无法连接本地服务')
    }
  })

  it('Electron 内直连失败时回落到 preload 白名单', async () => {
    setBridge('bridge-token-1234567890')
    const bridgeGet = vi.fn(async () => [{ id: 'via-bridge' }])
    const bridgeApi = window.api!
    bridgeApi.local.get = bridgeGet as unknown as (typeof bridgeApi.local)['get']
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockRejectedValue(new TypeError('CORS blocked'))
    )

    const result = await local.get('/projects')

    expect(result).toEqual([{ id: 'via-bridge' }])
    expect(bridgeGet).toHaveBeenCalledWith('/projects')
  })

  it('未知异常也转成中文兜底文案', () => {
    expect(toChineseError(new TypeError('Failed to fetch'))).toBe('操作失败，请稍后重试')
  })
})
