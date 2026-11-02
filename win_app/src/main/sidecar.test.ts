// @vitest-environment node
import { EventEmitter } from 'node:events'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  SidecarManager,
  parseSidecarOutput,
  type SidecarChild,
  type SpawnFn
} from './sidecar'

let tempDirs: string[] = []

async function makeDataDir(token?: string): Promise<string> {
  const dir = await mkdtemp(join(tmpdir(), 'winapp-sidecar-'))
  tempDirs.push(dir)
  if (token) {
    await writeFile(join(dir, 'local_token'), token, 'utf8')
  }
  return dir
}

function fakeChild(pid = 4321) {
  const stdout = new EventEmitter()
  const stderr = new EventEmitter()
  const kill = vi.fn(() => true)
  const child = { pid, stdout, stderr, kill } as unknown as SidecarChild
  return { child, stdout, stderr, kill }
}

function okResponse(): Response {
  return { ok: true, status: 200 } as Response
}

afterEach(async () => {
  await Promise.all(tempDirs.map((dir) => rm(dir, { recursive: true, force: true })))
  tempDirs = []
})

describe('parseSidecarOutput', () => {
  it('解析 stdout 里的监听地址与端口', () => {
    const parsed = parseSidecarOutput(
      'INFO:     Uvicorn running on http://127.0.0.1:61234 (Press CTRL+C to quit)'
    )
    expect(parsed.baseUrl).toBe('http://127.0.0.1:61234')
    expect(parsed.port).toBe(61234)
  })

  it('解析 stdout 里的本地 token', () => {
    const parsed = parseSidecarOutput('INFO: local_token=abcdefghijklmnop1234')
    expect(parsed.token).toBe('abcdefghijklmnop1234')
    expect(parseSidecarOutput('no useful output')).toEqual({})
  })
})

describe('SidecarManager', () => {
  it('生产模式：随机端口、启动参数、健康检查、stdout token、退出 kill', async () => {
    const dataDir = await makeDataDir('file-token-0123456789')
    const fake = fakeChild()
    const stdoutToken = 'stdout-token-abcdef123456'
    const spawnFn = vi.fn<SpawnFn>(() => {
      queueMicrotask(() => {
        fake.stdout.emit('data', `INFO: local_token=${stdoutToken}\n`)
        fake.stdout.emit('data', 'Uvicorn running on http://127.0.0.1:54321\n')
      })
      return fake.child
    })
    const fetchFn = vi.fn<typeof fetch>(async () => okResponse())
    const portProvider = vi.fn(async () => 54321)
    const manager = new SidecarManager({
      mode: 'prod',
      dataDir,
      executable: 'C:\\app\\win_py\\win_py.exe',
      spawnFn,
      fetchFn,
      portProvider,
      healthTimeoutMs: 500,
      healthIntervalMs: 5
    })

    const info = await manager.start()

    expect(portProvider).toHaveBeenCalledTimes(1)
    expect(spawnFn).toHaveBeenCalledTimes(1)
    const [command, args, options] = spawnFn.mock.calls[0]
    expect(command).toBe('C:\\app\\win_py\\win_py.exe')
    expect(args).toEqual([])
    expect(options.env).toMatchObject({
      WINPY_PORT: '54321',
      WINPY_DATA_DIR: dataDir
    })
    expect(fetchFn).toHaveBeenCalledWith(
      'http://127.0.0.1:54321/health',
      expect.anything()
    )
    expect(info.baseUrl).toBe('http://127.0.0.1:54321')
    expect(info.token).toBe(stdoutToken)
    expect(info.pid).toBe(4321)

    await manager.stop()
    expect(fake.kill).toHaveBeenCalledTimes(1)
  })

  it('stdout 没有 token 时回落到 data/local_token', async () => {
    const fileToken = 'file-fallback-token-123456'
    const dataDir = await makeDataDir(fileToken)
    const fake = fakeChild()
    const spawnFn = vi.fn<SpawnFn>(() => fake.child)
    const manager = new SidecarManager({
      mode: 'prod',
      dataDir,
      executable: 'win_py.exe',
      spawnFn,
      fetchFn: vi.fn<typeof fetch>(async () => okResponse()),
      portProvider: async () => 54322,
      healthTimeoutMs: 200,
      healthIntervalMs: 5
    })

    const info = await manager.start()
    expect(info.token).toBe(fileToken)
    await manager.stop()
  })

  it('开发模式只连接 WINPY_URL，不 spawn 子进程', async () => {
    const token = 'dev-token-0123456789abcdef'
    const dataDir = await makeDataDir(token)
    const spawnFn = vi.fn<SpawnFn>()
    const fetchFn = vi.fn<typeof fetch>()
    const manager = new SidecarManager({
      mode: 'dev',
      dataDir,
      devUrl: 'http://127.0.0.1:9999/',
      spawnFn,
      fetchFn
    })

    const info = await manager.start()
    expect(info).toMatchObject({
      baseUrl: 'http://127.0.0.1:9999',
      token,
      mode: 'dev'
    })
    expect(spawnFn).not.toHaveBeenCalled()
    expect(fetchFn).not.toHaveBeenCalled()
    await manager.stop()
  })

  it('健康检查超时抛出中文错误，且仍可 kill 子进程', async () => {
    const dataDir = await makeDataDir('timeout-token-0123456789')
    const fake = fakeChild()
    const manager = new SidecarManager({
      mode: 'prod',
      dataDir,
      executable: 'win_py.exe',
      spawnFn: vi.fn<SpawnFn>(() => fake.child),
      fetchFn: vi.fn<typeof fetch>(async () => ({ ok: false, status: 503 } as Response)),
      portProvider: async () => 54323,
      healthTimeoutMs: 15,
      healthIntervalMs: 5
    })

    await expect(manager.start()).rejects.toThrow('本地服务启动失败')
    await manager.stop()
    expect(fake.kill).toHaveBeenCalledTimes(1)
  })

  it('缺少可执行文件时给出中文错误', async () => {
    const dataDir = await makeDataDir('no-exe-token-0123456789')
    const manager = new SidecarManager({ mode: 'prod', dataDir })
    await expect(manager.start()).rejects.toThrow('未找到本地服务程序')
  })
})
