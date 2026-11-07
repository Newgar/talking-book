import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocalApiError, accountApi, toChineseError } from './local'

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

describe('account api', () => {
  it('GET /account 返回账户信息并带上本地令牌', async () => {
    const token = 'account-token-1234567890'
    setBridge(token)
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        id: 7,
        nickname: '点读书用户7',
        points_balance: 980,
        device_id_masked: 'ABCD****WXYZ',
        usage: {
          today_points: 20,
          total_points: 120,
          today_calls: 2,
          total_calls: 9
        },
        recent_usage: [
          {
            id: 1,
            modality: 'image',
            model: 'flux',
            type: 'image',
            type_label: '图片生成',
            points: 20,
            created_at: '2026-11-02T10:00:00Z'
          }
        ]
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const info = await accountApi.get()

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/account')
    expect(init?.method).toBe('GET')
    expect((init?.headers as Record<string, string>)['X-Local-Token']).toBe(token)
    expect(info.points_balance).toBe(980)
    expect(info.device_id_masked).toBe('ABCD****WXYZ')
    expect(info.usage.today_points).toBe(20)
    expect(info.recent_usage).toEqual([
      {
        id: 1,
        modality: 'image',
        model: 'flux',
        type: 'image',
        type_label: '图片生成',
        qty: undefined,
        points: 20,
        points_after: null,
        created_at: '2026-11-02T10:00:00Z'
      }
    ])
  })

  it('GET /account/usage 按 limit/offset 分页并兼容 usage 字段', async () => {
    setBridge('usage-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        total: 1,
        usage: [
          {
            id: 3,
            modality: 'tts',
            model: 'speech-1',
            points: 8,
            created_at: '2026-11-02T11:00:00Z'
          }
        ]
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const page = await accountApi.usage(20, 40)

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/account/usage?limit=20&offset=40')
    expect(init?.method).toBe('GET')
    expect(page.total).toBe(1)
    expect(page.items).toHaveLength(1)
    expect(page.items[0]).toMatchObject({ id: 3, modality: 'tts', points: 8 })
  })

  it('GET /account/ledger 按 limit 读取流水并兼容 ledger 字段', async () => {
    setBridge('ledger-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        balance: 90,
        total: 1,
        ledger: [
          {
            id: 5,
            type: 'consume',
            amount_points: -10,
            points_after: 90,
            note: '插图生成',
            created_at: '2026-11-02T12:00:00Z'
          }
        ]
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const page = await accountApi.ledger(10)

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/account/ledger?limit=10')
    expect(init?.method).toBe('GET')
    expect(page.points_balance).toBe(90)
    expect(page.items[0]).toMatchObject({ type: 'consume', amount_points: -10 })
  })

  it('POST /account/refresh 触发云端重新开户', async () => {
    setBridge('refresh-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        ok: true,
        registered: true,
        device_id_masked: 'ABCD****WXYZ',
        points_balance: 100
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await accountApi.refresh()

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/account/refresh')
    expect(init?.method).toBe('POST')
    expect(result.registered).toBe(true)
    expect(result.device_id_masked).toBe('ABCD****WXYZ')
  })

  it('未注册时把后端 detail 转成中文提示', async () => {
    setBridge('unbound-token-1234567890')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(
        jsonResponse({ detail: '尚未注册云端账号，请刷新账号后重试' }, 401)
      )
    )

    try {
      await accountApi.get()
      throw new Error('should throw')
    } catch (error) {
      expect(error).toBeInstanceOf(LocalApiError)
      expect((error as Error).message).toBe('尚未注册云端账号，请刷新账号后重试')
      expect(toChineseError(error)).toBe('尚未注册云端账号，请刷新账号后重试')
    }
  })

  it('刷新账户返回错误时转成 LocalApiError 中文提示', async () => {
    setBridge('refresh-error-token-1234567890')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(
        jsonResponse({ ok: false, registered: false, error: '云端开户失败：云端不可达' })
      )
    )

    await expect(accountApi.refresh()).rejects.toThrow('云端开户失败：云端不可达')
  })

  it('网络失败时给出中文连接提示', async () => {
    Reflect.deleteProperty(window, 'api')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockRejectedValue(new TypeError('Failed to fetch'))
    )

    try {
      await accountApi.usage()
      throw new Error('should throw')
    } catch (error) {
      expect(error).toBeInstanceOf(LocalApiError)
      expect((error as Error).message).toContain('无法连接本地服务')
      expect(toChineseError(error)).toContain('无法连接本地服务')
    }
  })
})
