import { contextBridge, ipcRenderer } from 'electron'
import type {
  ApiBridge,
  LocalBridge,
  SidecarMeta,
  TaskProgress
} from '../shared/types'

interface BridgeResult {
  ok: boolean
  status: number
  data?: unknown
  error?: string
}

const meta = ipcRenderer.sendSync('sidecar:info') as SidecarMeta

async function call(method: string, path: string, body?: unknown): Promise<unknown> {
  const result = (await ipcRenderer.invoke('local:request', {
    method,
    path,
    body
  })) as BridgeResult
  if (!result || !result.ok) {
    throw new Error(result?.error || '本地请求失败')
  }
  return result.data
}

const local = {
  get: (path: string) => call('GET', path),
  post: (path: string, body?: unknown) => call('POST', path, body),
  put: (path: string, body?: unknown) => call('PUT', path, body),
  del: (path: string, body?: unknown) => call('DELETE', path, body)
} as LocalBridge

const api: ApiBridge = {
  local,
  meta: {
    version: meta?.version || '0.0.0',
    mode: meta?.mode === 'prod' ? 'prod' : 'dev',
    localBaseUrl: meta?.localBaseUrl || '',
    token: meta?.token || '',
    ...(meta?.error ? { error: meta.error } : {})
  },
  onProgress: (callback: (progress: TaskProgress) => void) => {
    ipcRenderer.on('task:progress', (_event, payload: TaskProgress) => callback(payload))
  },
  showItemInFolder: (path: string) => ipcRenderer.invoke('shell:show-item', path)
}

contextBridge.exposeInMainWorld('api', api)
