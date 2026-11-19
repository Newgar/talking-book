import { ipcMain, net, protocol, session, shell, type Session } from 'electron'
import { resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import type { SidecarMeta } from '../shared/types'
import type { SidecarManager } from './sidecar'

const ALLOWED_METHODS = new Set(['GET', 'POST', 'PUT', 'DELETE'])
/** 书籍 / 角色 id；允许前导下划线以读取 characters/_drafts 草稿图。 */
const RESOURCE_ID = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$/

export interface IpcContext {
  sidecar: SidecarManager
  version: string
  /** 启动失败时给渲染层的中文提示。 */
  startupError?: string
}

interface LocalRequestPayload {
  method?: unknown
  path?: unknown
  body?: unknown
}

interface LocalRequestResult {
  ok: boolean
  status: number
  data?: unknown
  error?: string
}

function toMeta(context: IpcContext): SidecarMeta & { error?: string } {
  const info = context.sidecar.current
  return {
    version: context.version,
    mode: info?.mode ?? 'prod',
    localBaseUrl: info?.baseUrl ?? '',
    token: info?.token ?? '',
    ...(context.startupError ? { error: context.startupError } : {})
  }
}

function errorDetail(data: unknown, status: number): string {
  if (data && typeof data === 'object' && 'detail' in data) {
    const detail = (data as { detail?: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) return detail
  }
  if (status === 401) return '本地访问令牌无效或缺失，请重启应用'
  if (status === 403) return '没有权限执行该操作'
  if (status === 404) return '请求的本地资源不存在'
  if (status === 409) return '数据冲突，请刷新后重试'
  return `本地服务请求失败（HTTP ${status}）`
}

async function requestLocal(
  context: IpcContext,
  payload: LocalRequestPayload | undefined
): Promise<LocalRequestResult> {
  const method = typeof payload?.method === 'string' ? payload.method.toUpperCase() : 'GET'
  const path = typeof payload?.path === 'string' ? payload.path : ''
  if (!ALLOWED_METHODS.has(method) || !path.startsWith('/') || path.startsWith('//')) {
    return { ok: false, status: 0, error: '本地请求参数不合法' }
  }
  const baseUrl = context.sidecar.baseUrl
  if (!baseUrl) {
    return { ok: false, status: 0, error: '本地服务尚未启动，请稍后重试' }
  }

  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = context.sidecar.token
  if (token) headers['X-Local-Token'] = token
  const body = payload?.body
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  try {
    const response = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    })
    const text = await response.text()
    let data: unknown = null
    if (text) {
      try {
        data = JSON.parse(text)
      } catch {
        data = text
      }
    }
    if (!response.ok) {
      return {
        ok: false,
        status: response.status,
        error: errorDetail(data, response.status)
      }
    }
    return { ok: true, status: response.status, data }
  } catch {
    return {
      ok: false,
      status: 0,
      error: `无法连接本地服务（${baseUrl}），请确认本地服务已启动`
    }
  }
}

/** 注册 IPC 白名单；渲染层只能通过 preload 暴露的方法调用。 */
export function registerIpcHandlers(context: IpcContext): void {
  ipcMain.on('sidecar:info', (event) => {
    event.returnValue = toMeta(context)
  })
  ipcMain.handle('app:version', () => context.version)
  ipcMain.handle('local:request', (_event, payload: LocalRequestPayload | undefined) =>
    requestLocal(context, payload)
  )
  // 只允许在系统文件管理器中定位文件，不接受任意 shell 命令。
  ipcMain.handle('shell:show-item', (_event, path: unknown) => {
    if (typeof path !== 'string' || !path.trim()) {
      return { ok: false, error: '文件路径不合法' }
    }
    try {
      shell.showItemInFolder(path)
      return { ok: true }
    } catch {
      return { ok: false, error: '打开文件夹失败' }
    }
  })
}

/**
 * win_py 未内置 CORS。渲染层从 file:// 或 Vite dev server 直连 127.0.0.1 时，
 * 浏览器会因跨域拦截带 X-Local-Token 的请求与预检。这里只对回环地址补 CORS 头，
 * 并把预检 OPTIONS 的 405 改写为 204，不放开外网与 webSecurity。
 */
export function installLocalCorsShim(target: Session = session.defaultSession): void {
  target.webRequest.onHeadersReceived(
    { urls: ['http://127.0.0.1:*/*', 'http://localhost:*/*'] },
    (details, callback) => {
      const responseHeaders: Record<string, string[]> = {}
      for (const [key, value] of Object.entries(details.responseHeaders ?? {})) {
        if (/^access-control-/i.test(key)) continue
        responseHeaders[key] = value
      }
      responseHeaders['Access-Control-Allow-Origin'] = ['*']
      responseHeaders['Access-Control-Allow-Methods'] = ['GET, POST, PUT, DELETE, OPTIONS']
      responseHeaders['Access-Control-Allow-Headers'] = ['X-Local-Token, Content-Type, Accept']
      responseHeaders['Access-Control-Allow-Private-Network'] = ['true']
      responseHeaders['Access-Control-Max-Age'] = ['600']
      if (details.method === 'OPTIONS') {
        callback({ responseHeaders, statusLine: 'HTTP/1.1 204 No Content' })
      } else {
        callback({ responseHeaders })
      }
    }
  )
}

/** 必须在 app.whenReady() 之前调用。 */
export function registerAssetScheme(): void {  protocol.registerSchemesAsPrivileged([
    {
      scheme: 'local-asset',
      privileges: {
        standard: true,
        secure: true,
        supportFetchAPI: true,
        stream: true
      }
    }
  ])
}

/**
 * 把 `local-asset://project/<projectId>/<相对路径>` 映射到 books/<id>/ 下的文件，
 * `local-asset://character/<characterId>/<相对路径>` 映射到 characters/<id>/ 下的文件。
 * 只允许读取对应目录内的资源，越界一律 404。
 */
export function registerAssetProtocol(booksRoot: string, charactersRoot?: string): void {
  const roots: Record<string, string> = { project: resolve(booksRoot) }
  if (charactersRoot) {
    roots.character = resolve(charactersRoot)
  }

  protocol.handle('local-asset', async (request) => {
    try {
      const url = new URL(request.url)
      const root = roots[url.hostname]
      if (!root) {
        return new Response('Not Found', { status: 404 })
      }
      const segments = url.pathname
        .split('/')
        .filter(Boolean)
        .map((segment) => decodeURIComponent(segment))
      const [resourceId, ...rest] = segments
      if (
        !resourceId ||
        !RESOURCE_ID.test(resourceId) ||
        rest.length === 0 ||
        rest.some(
          (segment) =>
            segment === '.' ||
            segment === '..' ||
            /[\\/:*?"<>|\0]/.test(segment)
        )
      ) {
        return new Response('Not Found', { status: 404 })
      }
      const target = resolve(root, resourceId, ...rest)
      const rootPrefix = `${root}${sep}`.toLowerCase()
      if (!target.toLowerCase().startsWith(rootPrefix)) {
        return new Response('Not Found', { status: 404 })
      }
      return await net.fetch(pathToFileURL(target).toString())
    } catch {
      return new Response('Not Found', { status: 404 })
    }
  })
}
