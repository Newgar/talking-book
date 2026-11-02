import type {
  ApiBridge,
  AppSettings,
  Book,
  BookPage,
  Character,
  CharacterCreatePayload,
  ExportResult,
  PageUpdatePayload,
  ProjectCreatePayload,
  ProjectSummary,
  TaskProgress,
  TemplateInfo
} from '../../shared/types'

const DEFAULT_LOCAL_BASE_URL = 'http://127.0.0.1:8765'

export class LocalApiError extends Error {
  readonly status: number

  constructor(message: string, status = 0) {
    super(message)
    this.name = 'LocalApiError'
    this.status = status
  }
}

function bridge(): ApiBridge | undefined {
  return typeof window === 'undefined' ? undefined : window.api
}

/** 优先取 preload 注入的 token，兜底取调试用全局变量。 */
export function resolveLocalToken(): string {
  const fromBridge = bridge()?.meta?.token
  if (fromBridge) return fromBridge
  if (typeof window !== 'undefined' && window.__LOCAL_TOKEN__) {
    return window.__LOCAL_TOKEN__
  }
  return ''
}

/** 优先取 preload 注入的地址（生产环境是随机端口），兜底 8765。 */
export function resolveLocalBaseUrl(): string {
  const fromBridge = bridge()?.meta?.localBaseUrl
  const injected = typeof window !== 'undefined' ? window.__LOCAL_BASE_URL__ : undefined
  const raw = fromBridge || injected || DEFAULT_LOCAL_BASE_URL
  return raw.replace(/\/+$/, '')
}

function extractDetail(data: unknown, status: number): string {
  if (data && typeof data === 'object') {
    const detail = (data as { detail?: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String((item as { msg?: unknown }).msg ?? '')
          }
          return ''
        })
        .filter(Boolean)
      if (parts.length) return `请求参数不合法：${parts.join('；')}`
    }
    const message = (data as { message?: unknown }).message
    if (typeof message === 'string' && message.trim()) return message
  }
  if (status === 401) return '本地访问令牌无效或缺失，请重启应用'
  if (status === 403) return '没有权限执行该操作'
  if (status === 404) return '请求的本地资源不存在'
  if (status === 409) return '数据冲突，请刷新后重试'
  if (status === 413) return '文件体积超过限制'
  if (status === 422) return '请求参数不合法'
  if (status >= 500) return `本地服务内部错误（HTTP ${status}）`
  return `本地请求失败（HTTP ${status}）`
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const baseUrl = resolveLocalBaseUrl()
  const token = resolveLocalToken()
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers['X-Local-Token'] = token
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    })
  } catch {
    // 极端情况下（CORS 注入失败/代理拦截）回落到 preload 白名单，保证不白屏。
    if (hasBridge()) {
      return viaBridge<T>(method, path, body)
    }
    throw new LocalApiError(
      `无法连接本地服务（${baseUrl}），请确认本地服务已启动后重试`
    )
  }

  const raw = await response.text()
  let data: unknown = null
  if (raw) {
    try {
      data = JSON.parse(raw)
    } catch {
      if (response.ok) {
        throw new LocalApiError('本地服务返回了无法解析的数据', response.status)
      }
    }
  }

  if (!response.ok) {
    throw new LocalApiError(extractDetail(data, response.status), response.status)
  }
  return data as T
}

function hasBridge(): boolean {
  return Boolean(bridge()?.local)
}

async function viaBridge<T>(method: string, path: string, body?: unknown): Promise<T> {
  const bridgeApi = bridge()
  if (!bridgeApi?.local) {
    throw new LocalApiError(
      `无法连接本地服务（${resolveLocalBaseUrl()}），请确认本地服务已启动后重试`
    )
  }
  try {
    switch (method) {
      case 'GET':
        return await bridgeApi.local.get<T>(path)
      case 'POST':
        return await bridgeApi.local.post<T>(path, body)
      case 'PUT':
        return await bridgeApi.local.put<T>(path, body)
      case 'DELETE':
        return await bridgeApi.local.del<T>(path, body)
      default:
        throw new LocalApiError(`不支持的请求方法：${method}`)
    }
  } catch (error) {
    if (error instanceof LocalApiError) throw error
    throw new LocalApiError(
      error instanceof Error ? error.message : '本地请求失败，请稍后重试'
    )
  }
}

/** 所有请求都会自动带上 X-Local-Token。 */
export const local = {
  get: <T = unknown>(path: string) => request<T>('GET', path),
  post: <T = unknown>(path: string, body?: unknown) => request<T>('POST', path, body),
  put: <T = unknown>(path: string, body?: unknown) => request<T>('PUT', path, body),
  del: <T = unknown>(path: string, body?: unknown) => request<T>('DELETE', path, body)
}

function id(value: string): string {
  return encodeURIComponent(value)
}

export const projectsApi = {
  list: () => local.get<ProjectSummary[]>('/projects'),
  get: (projectId: string) => local.get<Book>(`/projects/${id(projectId)}`),
  create: (payload: ProjectCreatePayload) => local.post<Book>('/projects', payload),
  update: (projectId: string, payload: Partial<ProjectCreatePayload>) =>
    local.put<Book>(`/projects/${id(projectId)}`, payload),
  remove: (projectId: string) => local.del<{ ok: boolean }>(`/projects/${id(projectId)}`),
  updatePage: (projectId: string, number: number, payload: PageUpdatePayload) =>
    local.put<BookPage>(`/projects/${id(projectId)}/pages/${number}`, payload),
  exportDocx: (projectId: string, templateId?: string) =>
    local.post<ExportResult>(`/projects/${id(projectId)}/export`, {
      template_id: templateId ?? null
    }),
  importV1: (projectId: string, content: unknown) =>
    local.post<Book>(`/projects/${id(projectId)}/import`, { content })
}

export const charactersApi = {
  list: () => local.get<Character[]>('/characters'),
  create: (payload: CharacterCreatePayload) => local.post<Character>('/characters', payload),
  update: (characterId: string, payload: Partial<CharacterCreatePayload>) =>
    local.put<Character>(`/characters/${id(characterId)}`, payload),
  remove: (characterId: string) => local.del<{ ok: boolean }>(`/characters/${id(characterId)}`)
}

export const templatesApi = {
  list: () => local.get<TemplateInfo[]>('/templates')
}

export const settingsApi = {
  get: () => local.get<AppSettings>('/settings'),
  update: (patch: Partial<Pick<AppSettings, 'cloud_base_url' | 'concurrency' | 'default_template'>>) =>
    local.put<AppSettings>('/settings', patch),
  cloudLogin: (email: string, password: string, machineCode?: string) =>
    local.post<{ token: string; user: Record<string, unknown> }>('/cloud/login', {
      email,
      password,
      machine_code: machineCode ?? null
    })
}

export const tasksApi = {
  create: (type: string, payload: Record<string, unknown>) =>
    local.post<{ task_id: string; reserved: number }>('/tasks', { type, payload }),
  get: (taskId: string) =>
    local.get<{
      id: string
      status: TaskProgress['status']
      progress: number
      error?: string
    }>(`/tasks/${id(taskId)}`),
  cancel: (taskId: string) => local.post<{ id: string }>(`/tasks/${id(taskId)}/cancel`)
}

/** local-asset:// 由主进程注册，只允许读取 books/<projectId>/ 内的文件。 */
export function localAssetUrl(projectId: string, relativePath: string): string {
  const segments = relativePath
    .replace(/\\/g, '/')
    .split('/')
    .filter(Boolean)
  if (!segments.length || segments.some((segment) => segment === '.' || segment === '..')) {
    return ''
  }
  return `local-asset://project/${id(projectId)}/${segments.map(id).join('/')}`
}

/** 把任意异常转成可直接展示的中文。 */
export function toChineseError(error: unknown): string {
  if (error instanceof LocalApiError) return error.message
  if (error instanceof Error && /[\u4e00-\u9fa5]/.test(error.message)) {
    return error.message
  }
  return '操作失败，请稍后重试'
}
