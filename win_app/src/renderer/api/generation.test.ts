import { afterEach, describe, expect, it, vi } from 'vitest'
import { charactersApi, generationApi, projectsApi } from './local'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body))
  } as unknown as Response
}

function setBridge(token = 'generation-token-123456'): void {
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
        localBaseUrl: 'http://127.0.0.1:8765',
        token
      }
    }
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(window, 'api')
})

describe('generation api', () => {
  it('大纲使用 POST /projects/{id}/generate/outline', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ schema_version: 2, meta: { id: 'book-1' } }))
    vi.stubGlobal('fetch', fetchMock)

    await generationApi.outline('book-1', {
      theme: '佩奇去动物园',
      page_count: 8,
      character_ids: ['peppa'],
      style: { border: { width_pt: 6 } }
    })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/generate/outline')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      theme: '佩奇去动物园',
      page_count: 8,
      character_ids: ['peppa'],
      style: { border: { width_pt: 6 } }
    })
  })

  it('生图指定页码时使用 POST 并带上 numbers', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ job_id: 'job-image-1' }, 202))
    vi.stubGlobal('fetch', fetchMock)

    const result = await generationApi.images('book-1', [2, 5])

    expect(result).toEqual({ job_id: 'job-image-1' })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/generate/images')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ numbers: [2, 5] })
  })

  it('整本生图不带页码时提交空对象', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ job_id: 'job-image-2' }, 202))
    vi.stubGlobal('fetch', fetchMock)

    await generationApi.images('book-1')

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/generate/images')
    expect(JSON.parse(String(init?.body))).toEqual({})
  })

  it('整本生图可同时生成封面', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ job_id: 'job-image-3' }, 202))
    vi.stubGlobal('fetch', fetchMock)

    await generationApi.images('book-1', undefined, { includeCover: true })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/generate/images')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ include_cover: true })
  })

  it('指定页码时同时带上 include_cover', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ job_id: 'job-image-4' }, 202))
    vi.stubGlobal('fetch', fetchMock)

    await generationApi.images('book-1', [1, 3], { includeCover: true })

    const [, init] = fetchMock.mock.calls[0]
    expect(JSON.parse(String(init?.body))).toEqual({ numbers: [1, 3], include_cover: true })
  })

  it('配音使用 POST /projects/{id}/generate/audio', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ job_id: 'job-audio-1' }, 202))
    vi.stubGlobal('fetch', fetchMock)

    await generationApi.audio('book-1', [3])

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/generate/audio')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ numbers: [3] })
  })

  it('任务状态使用 GET /jobs/{id}', async () => {
    setBridge()
    const job = {
      id: 'job-1',
      kind: 'images',
      status: 'running',
      progress: 40,
      pages_done: 2,
      pages_failed: 0
    }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(job))
    vi.stubGlobal('fetch', fetchMock)

    await expect(generationApi.job('job-1')).resolves.toEqual(job)

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/jobs/job-1')
    expect(init?.method).toBe('GET')
  })

  it('项目运行中任务使用 GET /projects/{id}/jobs', async () => {
    setBridge()
    const jobs = [
      {
        id: 'job-image-1',
        kind: 'image',
        status: 'running',
        progress: 42,
        message: '正在生成插图',
        pages_done: [1, 2],
        pages_failed: [],
        total: 12
      }
    ]
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ jobs }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(generationApi.projectJobs('book-1')).resolves.toEqual({ jobs })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/jobs')
    expect(init?.method).toBe('GET')
  })
})

describe('projects page regenerate api', () => {
  it('换一个（指定内容）使用 POST /projects/{id}/pages/{n}/regenerate', async () => {
    setBridge()
    const updated = {
      number: 2,
      character_ids: ['peppa'],
      word_cn: '消防车',
      word_en: 'Fire engine',
      visual_description: '佩奇坐上消防车',
      image_prompt: 'peppa driving a fire engine',
      transcript_cn: '这是消防车',
      image: '',
      audio: '',
      status: { script: 'done', image: 'pending', audio: 'pending' }
    }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const result = await projectsApi.regeneratePage('book-1', 2, {
      mode: 'specified',
      word_cn: '消防车'
    })

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/pages/2/regenerate')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ mode: 'specified', word_cn: '消防车' })
  })

  it('换一个（随机内容）只提交 mode', async () => {
    setBridge()
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ number: 3, word_cn: '长颈鹿' }))
    vi.stubGlobal('fetch', fetchMock)

    await projectsApi.regeneratePage('book-1', 3, { mode: 'random' })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/pages/3/regenerate')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ mode: 'random' })
  })

  it('重新生成画面（AI 重写）使用 POST /projects/{id}/pages/{n}/visual 并提交空对象', async () => {
    setBridge()
    const updated = {
      number: 2,
      visual_description: '佩奇在雨后的水坑里跳来跳去',
      image_prompt: 'peppa jumping in puddles',
      audio: 'audio/2.mp3',
      status: { script: 'done', image: 'pending', audio: 'done' }
    }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const result = await projectsApi.regenerateVisual('book-1', 2)

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/pages/2/visual')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({})
  })

  it('自定义画面描述时提交 visual_description', async () => {
    setBridge()
    const updated = { number: 2, visual_description: '佩奇打伞', image_prompt: 'peppa with umbrella' }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const result = await projectsApi.regenerateVisual('book-1', 2, {
      visual_description: '佩奇打伞'
    })

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/pages/2/visual')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ visual_description: '佩奇打伞' })
  })

  it('重新生成提示词使用 POST /projects/{id}/pages/{n}/prompt', async () => {
    setBridge()
    const updated = { number: 4, image_prompt: 'new prompt' }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const result = await projectsApi.regeneratePrompt('book-1', 4)

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/pages/4/prompt')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBeUndefined()
  })
})

describe('projects cover api', () => {
  it('保存封面使用 PUT /projects/{id}/cover', async () => {
    setBridge()
    const updated = {
      schema_version: 4,
      meta: { id: 'book-1', title_cn: '消防站的一天' },
      style: {},
      characters: [],
      cover: {
        character_ids: ['peppa'],
        visual_description: '佩奇站在消防站门口',
        image_prompt: '',
        image: '',
        status: { image: 'pending' }
      },
      pages: []
    }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const result = await projectsApi.updateCover('book-1', {
      title_cn: '消防站的一天',
      visual_description: '佩奇站在消防站门口'
    })

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/cover')
    expect(init?.method).toBe('PUT')
    expect(JSON.parse(String(init?.body))).toEqual({
      title_cn: '消防站的一天',
      visual_description: '佩奇站在消防站门口'
    })
  })

  it('重新生成封面提示词使用 POST /projects/{id}/cover/prompt', async () => {
    setBridge()
    const updated = { schema_version: 4, meta: { id: 'book-1' }, cover: { image_prompt: 'new' } }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const result = await projectsApi.regenerateCoverPrompt('book-1')

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/projects/book-1/cover/prompt')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBeUndefined()
  })
})

describe('characters api ref upload', () => {
  it('使用 multipart 上传参考图，不手动设置 Content-Type', async () => {
    setBridge('ref-token-1234567890')
    const updated = {
      id: 'peppa',
      name_cn: '佩奇',
      ref_images: ['ref/reference.png']
    }
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)

    const file = new File(['fake-png'], 'peppa.png', { type: 'image/png' })
    const result = await charactersApi.uploadRef('peppa', file)

    expect(result).toEqual(updated)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8765/characters/peppa/ref')
    expect(init?.method).toBe('POST')

    const headers = init?.headers as Record<string, string>
    expect(headers['X-Local-Token']).toBe('ref-token-1234567890')
    expect(headers['Content-Type']).toBeUndefined()

    expect(init?.body).toBeInstanceOf(FormData)
    const form = init?.body as FormData
    expect(form.get('file')).toBe(file)
  })
})
