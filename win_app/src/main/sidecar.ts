import { spawn as nodeSpawn, type SpawnOptions } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { join } from 'node:path'
import type { SidecarMode } from '../shared/types'

export const DEFAULT_DEV_URL = 'http://127.0.0.1:8765'
const DEFAULT_HEALTH_TIMEOUT_MS = 30_000
const DEFAULT_HEALTH_INTERVAL_MS = 250

export class SidecarError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'SidecarError'
  }
}

export interface SidecarInfo {
  baseUrl: string
  token: string
  mode: SidecarMode
  pid?: number
}

export interface SidecarChild {
  pid?: number
  stdout?: { on(event: 'data', listener: (chunk: unknown) => void): unknown } | null
  stderr?: { on(event: 'data', listener: (chunk: unknown) => void): unknown } | null
  kill(signal?: NodeJS.Signals | number): boolean
}

export type SpawnFn = (
  command: string,
  args: readonly string[],
  options: SpawnOptions
) => SidecarChild

export interface SidecarOptions {
  mode: SidecarMode
  /** 本地数据目录（生产为 userData/data，开发为 win_py/data）。 */
  dataDir: string
  /** 开发模式地址，默认读 WINPY_URL，再回落到 127.0.0.1:8765。 */
  devUrl?: string
  /** 生产模式可执行文件路径，由 main/index.ts 解析。 */
  executable?: string
  tokenPath?: string
  spawnFn?: SpawnFn
  fetchFn?: typeof fetch
  portProvider?: () => Promise<number>
  sleep?: (ms: number) => Promise<void>
  healthTimeoutMs?: number
  healthIntervalMs?: number
  env?: NodeJS.ProcessEnv
  logger?: (message: string) => void
}

export function normalizeBaseUrl(raw: string): string {
  const value = (raw || '').trim().replace(/\/+$/, '')
  if (!/^https?:\/\/[^\s]+$/i.test(value)) {
    throw new SidecarError(`本地服务地址不合法：${raw || '(空)'}`)
  }
  return value
}

/** 从 sidecar 的 stdout 里尽力解析 token / 实际监听地址。 */
export function parseSidecarOutput(line: string): {
  token?: string
  baseUrl?: string
  port?: number
} {
  const result: { token?: string; baseUrl?: string; port?: number } = {}
  const token = /(?:local[_-]?token|token)\s*[:=]\s*["']?([A-Za-z0-9_\-./+=]{16,})/i.exec(line)
  if (token) {
    result.token = token[1]
  }
  const url = /(https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\]):(\d{2,5}))/.exec(line)
  if (url) {
    result.baseUrl = url[1]
    result.port = Number(url[2])
  }
  return result
}

export function findFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer()
    server.unref()
    server.once('error', (error) => reject(new SidecarError(`无法分配本地端口：${error.message}`)))
    server.listen(0, '127.0.0.1', () => {
      const address = server.address()
      const port = typeof address === 'object' && address ? address.port : 0
      server.close((error) => {
        if (error) {
          reject(new SidecarError(`无法释放本地端口：${error.message}`))
        } else if (!port) {
          reject(new SidecarError('本地服务端口分配失败'))
        } else {
          resolve(port)
        }
      })
    })
  })
}

function defaultSleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

/**
 * 本地 win_py 服务的生命周期管理。
 *
 * - 开发模式：不启动子进程，直接连 WINPY_URL（默认 8765），token 读 data/local_token。
 * - 生产模式：随机空闲端口 spawn win_py.exe，轮询 /health，退出时 kill。
 */
export class SidecarManager {
  private readonly options: SidecarOptions
  private readonly fetchFn: typeof fetch
  private readonly sleep: (ms: number) => Promise<void>
  private child: SidecarChild | null = null
  private info: SidecarInfo | null = null
  private stdoutToken = ''

  constructor(options: SidecarOptions) {
    this.options = options
    this.fetchFn = options.fetchFn ?? globalThis.fetch.bind(globalThis)
    this.sleep = options.sleep ?? defaultSleep
  }

  get current(): SidecarInfo | null {
    return this.info
  }

  get baseUrl(): string {
    return this.info?.baseUrl ?? ''
  }

  get token(): string {
    return this.info?.token ?? ''
  }

  async start(): Promise<SidecarInfo> {
    if (this.info) {
      return this.info
    }
    if (this.options.mode === 'dev') {
      const raw = this.options.devUrl || process.env.WINPY_URL || DEFAULT_DEV_URL
      const baseUrl = normalizeBaseUrl(raw)
      const token = await this.readToken()
      this.info = { baseUrl, token, mode: 'dev' }
      this.options.logger?.(`[sidecar] 开发模式连接 ${baseUrl}`)
      return this.info
    }
    return this.startProduction()
  }

  private async startProduction(): Promise<SidecarInfo> {
    if (!this.options.executable) {
      throw new SidecarError('未找到本地服务程序（win_py.exe），请重新安装应用')
    }
    const port = await (this.options.portProvider ?? findFreePort)()
    const baseUrl = `http://127.0.0.1:${port}`
    this.info = { baseUrl, token: '', mode: 'prod' }

    const spawnFn = this.options.spawnFn ?? (nodeSpawn as unknown as SpawnFn)
    const child = spawnFn(this.options.executable, [], {
      env: {
        ...(this.options.env ?? process.env),
        WINPY_PORT: String(port),
        WINPY_DATA_DIR: this.options.dataDir,
        PYTHONIOENCODING: 'utf-8'
      },
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe']
    })
    this.child = child
    this.attachOutput(child)
    this.options.logger?.(`[sidecar] 启动 ${this.options.executable}，端口 ${port}，pid ${child.pid ?? '?'}`)

    try {
      await this.waitForHealth(baseUrl)
    } catch (error) {
      // 保留 child 引用，app.quit 时仍会 kill。
      throw error
    }

    const fileToken = await this.readToken()
    const token = this.stdoutToken || fileToken
    this.info = { baseUrl, token, mode: 'prod', pid: child.pid }
    if (!token) {
      this.options.logger?.('[sidecar] 警告：未读取到本地访问令牌，界面会提示离线')
    }
    return this.info
  }

  private attachOutput(child: SidecarChild): void {
    const handle = (chunk: unknown) => {
      const text = String(chunk)
      for (const line of text.split(/\r?\n/)) {
        if (!line.trim()) continue
        const parsed = parseSidecarOutput(line)
        if (parsed.token) {
          this.stdoutToken = parsed.token
        }
        const safeLine = line.replace(
          /((?:local[_-]?token|token)\s*[:=]\s*)\S+/gi,
          '$1***'
        )
        this.options.logger?.(`[win_py] ${safeLine}`)
      }
    }
    child.stdout?.on('data', handle)
    child.stderr?.on('data', handle)
  }

  private async waitForHealth(baseUrl: string): Promise<void> {
    const timeout = this.options.healthTimeoutMs ?? DEFAULT_HEALTH_TIMEOUT_MS
    const interval = this.options.healthIntervalMs ?? DEFAULT_HEALTH_INTERVAL_MS
    const deadline = Date.now() + timeout
    let lastError = ''
    while (Date.now() <= deadline) {
      try {
        const response = await this.fetchFn(`${baseUrl}/health`, {
          signal: AbortSignal.timeout(5_000)
        })
        if (response.ok) {
          return
        }
        lastError = `HTTP ${response.status}`
      } catch (error) {
        lastError = error instanceof Error ? error.message : String(error)
      }
      await this.sleep(interval)
    }
    throw new SidecarError(
      `本地服务启动失败（健康检查超时${lastError ? `：${lastError}` : ''}）`
    )
  }

  /** 单次健康检查，供启动流程与诊断使用。 */
  async checkHealth(baseUrl?: string): Promise<boolean> {
    const target = baseUrl || this.baseUrl
    if (!target) return false
    try {
      const response = await this.fetchFn(`${normalizeBaseUrl(target)}/health`, {
        signal: AbortSignal.timeout(3_000)
      })
      return response.ok
    } catch {
      return false
    }
  }

  private async readToken(): Promise<string> {
    const path = this.options.tokenPath ?? join(this.options.dataDir, 'local_token')
    try {
      const token = (await readFile(path, 'utf8')).trim()
      return token.length >= 16 ? token : ''
    } catch {
      return ''
    }
  }

  async stop(): Promise<void> {
    const child = this.child
    this.child = null
    this.info = null
    this.stdoutToken = ''
    if (!child) return
    try {
      child.kill()
      this.options.logger?.('[sidecar] 已停止本地服务子进程')
    } catch (error) {
      this.options.logger?.(
        `[sidecar] 停止子进程失败：${error instanceof Error ? error.message : String(error)}`
      )
    }
  }
}
