/**
 * 统一 HTTP 客户端。
 *
 * 约定：
 * - 路径以 `/` 开头时拼到 `VITE_API_BASE` 后面，也可直接传完整 URL；
 * - 自动带上 `Authorization: Bearer <token>`；
 * - 401：清空本地 token 并跳转登录页；
 * - 非 2xx：抛出带中文提示的 `ApiError`。
 */

export const TOKEN_KEY = 'admin_token'

const DEFAULT_API_BASE = 'http://127.0.0.1:8000/api/v1'

export const API_BASE = (
  import.meta.env.VITE_API_BASE || DEFAULT_API_BASE
).replace(/\/+$/, '')

export class ApiError extends Error {
  readonly status: number
  readonly payload: unknown

  constructor(message: string, status: number, payload?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.payload = payload
  }
}

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? ''
  } catch {
    return ''
  }
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken(): void {
  try {
    localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* 忽略隐私模式等场景下的存储异常 */
  }
}

function defaultUnauthorizedHandler(): void {
  if (typeof window !== 'undefined' && window.location) {
    window.location.assign('/login')
  }
}

let unauthorizedHandler: () => void = defaultUnauthorizedHandler

/** 便于测试或宿主环境替换 401 后的跳转行为。 */
export function setUnauthorizedHandler(handler: () => void): void {
  unauthorizedHandler = handler
}

const STATUS_TEXT: Record<number, string> = {
  400: '请求参数有误',
  401: '登录已过期，请重新登录',
  402: '积分不足',
  403: '没有权限执行该操作',
  404: '请求的资源不存在',
  409: '操作冲突，请刷新后重试',
  422: '提交的数据不合法',
  429: '请求过于频繁，请稍后重试',
  500: '服务器内部错误',
  502: '网关错误，请稍后重试',
  503: '服务暂不可用，请稍后重试',
  504: '请求超时，请稍后重试',
}

function extractDetail(payload: unknown): string {
  if (typeof payload === 'string') {
    return payload.trim()
  }
  if (!payload || typeof payload !== 'object') {
    return ''
  }
  const record = payload as Record<string, unknown>
  const detail = record.detail ?? record.message ?? record.error
  if (typeof detail === 'string') {
    return detail.trim()
  }
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === 'string') return item
        if (item && typeof item === 'object' && typeof (item as { msg?: unknown }).msg === 'string') {
          return (item as { msg: string }).msg
        }
        return ''
      })
      .filter(Boolean)
      .join('；')
  }
  return ''
}

function buildErrorMessage(status: number, payload: unknown): string {
  const base = STATUS_TEXT[status] ?? '请求失败'
  const detail = extractDetail(payload)
  if (!detail) {
    return `${base}（状态码 ${status}）`
  }
  // 后端已经返回中文说明时直接展示，避免重复拼接。
  const hasChinese = /[\u4e00-\u9fa5]/.test(detail)
  return hasChinese ? detail : `${base}：${detail}`
}

function resolveUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path
  }
  return `${API_BASE}/${path.replace(/^\/+/, '')}`
}

async function readPayload(response: Response): Promise<unknown> {
  const contentType = response.headers.get('content-type') ?? ''
  try {
    if (contentType.includes('application/json')) {
      return await response.json()
    }
    const text = await response.text()
    return text || null
  } catch {
    return null
  }
}

export async function request<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers ?? {})
  const token = getToken()
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  let response: Response
  try {
    response = await fetch(resolveUrl(path), { ...options, headers })
  } catch {
    throw new ApiError('网络连接失败，请检查后端服务是否启动', 0)
  }

  const payload = await readPayload(response)

  if (response.status === 401) {
    clearToken()
    unauthorizedHandler()
    const detail = extractDetail(payload)
    const message = detail && /[\u4e00-\u9fa5]/.test(detail) ? detail : STATUS_TEXT[401]
    throw new ApiError(message, 401, payload)
  }

  if (!response.ok) {
    throw new ApiError(buildErrorMessage(response.status, payload), response.status, payload)
  }

  return payload as T
}

/** 后端列表接口可能直接返回数组，也可能包在 `items` / `users` 里。 */
export function asList<T>(data: unknown, key = 'items'): T[] {
  if (Array.isArray(data)) {
    return data as T[]
  }
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>
    const candidate =
      record[key] ??
      record.items ??
      record.list ??
      record.users ??
      record.templates ??
      record.prices ??
      record.ledger
    if (Array.isArray(candidate)) {
      return candidate as T[]
    }
    // 兼容其他字段名：返回对象里第一个数组值。
    for (const value of Object.values(record)) {
      if (Array.isArray(value)) {
        return value as T[]
      }
    }
  }
  return []
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message
  }
  if (error instanceof Error && error.message) {
    return error.message
  }
  return '请求失败，请稍后重试'
}
