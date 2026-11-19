import { afterEach, describe, expect, it, vi } from 'vitest'
import { modelSettingsApi, systemApi, toChineseError } from './local'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body))
  } as unknown as Response
}

function setBridge(token: string, baseUrl = 'http://127.0.0.1:8766'): void {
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

describe('system api', () => {
  it('GET /system/info 返回模式与能力', async () => {
    setBridge('system-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        mode: 'local',
        version: '1.0.0',
        capabilities: {
          account: false,
          billing: false,
          model_config: true,
          cloud_settings: false
        }
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const info = await systemApi.info()

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8766/system/info')
    expect(init?.method).toBe('GET')
    expect(info.mode).toBe('local')
    expect(info.capabilities.model_config).toBe(true)
  })
})

describe('model settings api', () => {
  it('GET /model-settings 返回三组模型配置', async () => {
    setBridge('models-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        chat: { base_url: 'https://api.example.com/v1', model: 'qwen-plus', timeout: 120, has_key: true },
        image: {
          base_url: 'https://api.example.com/v1',
          model: 'wanx-v1',
          size: '1024x1024',
          timeout: 120,
          has_key: false
        },
        tts: {
          provider: 'bailian',
          base_url: 'https://dashscope.aliyuncs.com',
          model: 'cosyvoice-v1',
          voice: 'longxiaochun',
          has_key: false
        },
        concurrency: 4
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const settings = await modelSettingsApi.get()

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8766/model-settings')
    expect(init?.method).toBe('GET')
    expect(settings.chat.has_key).toBe(true)
    expect(settings.concurrency).toBe(4)
  })

  it('PUT /model-settings 只提交传入的字段', async () => {
    setBridge('models-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ chat: { base_url: '', model: 'qwen-max', timeout: 120, has_key: true } })
    )
    vi.stubGlobal('fetch', fetchMock)

    await modelSettingsApi.update({ chat: { model: 'qwen-max' }, concurrency: 6 })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8766/model-settings')
    expect(init?.method).toBe('PUT')
    expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json')
    expect(init?.body).toBe(JSON.stringify({ chat: { model: 'qwen-max' }, concurrency: 6 }))
  })

  it('POST /model-settings/test 提交 kind 并解析 ok/message', async () => {
    setBridge('models-token-1234567890')
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ ok: true, message: '文本模型连接成功' })
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await modelSettingsApi.test('chat')

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8766/model-settings/test')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBe(JSON.stringify({ kind: 'chat' }))
    expect(result).toEqual({ ok: true, message: '文本模型连接成功' })
  })

  it('后端返回 success/error 时也能容错解析', async () => {
    setBridge('models-token-1234567890')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(
        jsonResponse({ success: false, error: 'API Key 无效' })
      )
    )

    await expect(modelSettingsApi.test('image')).resolves.toEqual({
      ok: false,
      message: 'API Key 无效'
    })
  })

  it('后端返回空响应时按测试成功处理', async () => {
    setBridge('models-token-1234567890')
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(undefined)))

    await expect(modelSettingsApi.test('tts')).resolves.toEqual({
      ok: true,
      message: '连接成功'
    })
  })

  it('测试失败的中文 detail 原样抛出', async () => {
    setBridge('models-token-1234567890')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(
        jsonResponse({ detail: '模型名称不能为空' }, 400)
      )
    )

    try {
      await modelSettingsApi.test('tts')
      throw new Error('should throw')
    } catch (error) {
      expect(toChineseError(error)).toBe('模型名称不能为空')
    }
  })
})
