import { app, BrowserWindow, session, shell } from 'electron'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { registerAssetProtocol, registerAssetScheme, installLocalCorsShim, registerIpcHandlers } from './ipc'
import { SidecarManager } from './sidecar'

registerAssetScheme()

const isDev = !app.isPackaged
let sidecar: SidecarManager | null = null
let mainWindow: BrowserWindow | null = null
let quitting = false

function resolveDataDir(): string {
  if (isDev) {
    return join(app.getAppPath(), '..', 'win_py', 'data')
  }
  return join(app.getPath('userData'), 'data')
}

function resolveTemplateRoot(): string {
  if (isDev) {
    return join(app.getAppPath(), '..', 'templates')
  }
  return join(process.resourcesPath, 'templates')
}

function resolveExecutable(): string | undefined {
  const candidates = [
    join(process.resourcesPath, 'win_py', 'win_py.exe'),
    join(process.resourcesPath, 'win_py.exe'),
    join(app.getAppPath(), '..', 'win_py.exe'),
    join(app.getAppPath(), '..', 'win_py', 'win_py.exe')
  ]
  return candidates.find((candidate) => existsSync(candidate))
}

function resolveStandaloneExecutable(): string | undefined {
  const candidates = [
    join(process.resourcesPath, 'standalone', 'standalone.exe'),
    join(process.resourcesPath, 'standalone.exe'),
    join(app.getAppPath(), '..', 'standalone.exe'),
    join(app.getAppPath(), '..', 'standalone', 'standalone.exe')
  ]
  return candidates.find((candidate) => existsSync(candidate))
}

function isLocalBackend(): boolean {
  const value = (process.env.DANDUSHU_BACKEND || '').trim().toLowerCase()
  return value === 'local' || value === 'standalone' || value === 'single'
}

function createWindow(): void {
  const window = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 1024,
    minHeight: 680,
    backgroundColor: '#f6f4ee',
    title: '点读书',
    show: false,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false
    }
  })
  mainWindow = window

  window.once('ready-to-show', () => window.show())
  window.on('closed', () => {
    if (mainWindow === window) {
      mainWindow = null
    }
  })
  window.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://') || url.startsWith('http://')) {
      void shell.openExternal(url)
    }
    return { action: 'deny' }
  })

  const rendererUrl = process.env.ELECTRON_RENDERER_URL
  if (rendererUrl) {
    void window.loadURL(rendererUrl)
  } else {
    void window.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

async function bootstrap(): Promise<void> {
  const dataDir = resolveDataDir()
  let startupError: string | undefined

  sidecar = new SidecarManager({
    mode: isDev ? 'dev' : 'prod',
    dataDir,
    devUrl:
      process.env.WINPY_URL ||
      (isLocalBackend() ? 'http://127.0.0.1:8766' : undefined),
    executable: isDev
      ? undefined
      : isLocalBackend()
        ? resolveStandaloneExecutable()
        : resolveExecutable(),
    env: {
      ...process.env,
      WINPY_TEMPLATES: resolveTemplateRoot()
    },
    logger: (message) => console.log(message)
  })

  registerAssetProtocol(join(dataDir, 'books'), join(dataDir, 'characters'))
  installLocalCorsShim()
  // 现场录音需要麦克风权限；仅放行 media，其它权限保持拒绝。
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
    callback(permission === 'media')
  })
  session.defaultSession.setPermissionCheckHandler((_wc, permission) => permission === 'media')
  registerIpcHandlers({
    sidecar,
    version: app.getVersion(),
    get startupError() {
      return startupError
    }
  })

  try {
    await sidecar.start()
  } catch (error) {
    startupError = error instanceof Error ? error.message : '本地服务启动失败'
    console.error(`[main] ${startupError}`)
  }

  // 启动失败也开窗，渲染层用中文空态提示，不白屏。
  createWindow()
}

app.whenReady().then(bootstrap).catch((error) => {
  console.error('[main] 应用初始化失败', error)
  if (!mainWindow) createWindow()
})

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow()
  }
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

app.on('before-quit', (event) => {
  if (quitting || !sidecar) return
  event.preventDefault()
  quitting = true
  const manager = sidecar
  sidecar = null
  void manager.stop().finally(() => app.quit())
})
