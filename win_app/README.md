# win_app — 点读书桌面端

Electron + React 18 + TypeScript + Vite（electron-vite）实现的桌面端外壳。主进程负责窗口与本地 `win_py` sidecar 生命周期，渲染层负责绘本列表、新建向导、编辑器、角色库与设置。

## 本地令牌的注入方式

渲染层通过 HTTP 直接调用本地服务（默认 `http://127.0.0.1:8765`），所有请求自动携带 `X-Local-Token`。令牌来源按顺序：

1. **首选：`window.api.meta.token`**。preload 通过同步 IPC 从主进程读取 sidecar 的地址与令牌，再经 `contextBridge` 暴露。
2. **兜底：`window.__LOCAL_TOKEN__`**。仅在浏览器里直接打开渲染层、没有 Electron preload 时，由开发者手动注入；`window.__LOCAL_BASE_URL__` 同理可覆盖本地地址。

主进程在开发模式下读取 `win_py/data/local_token`；生产模式启动随包的 `win_py.exe` 后，优先从子进程 stdout 解析 `local_token=...`，读不到时回落到数据目录下的 `local_token` 文件。

`win_py` 没有内置 CORS，而渲染层在 `file://` 或 Vite dev server 下直连 `127.0.0.1` 属于跨域。主进程用 `webRequest.onHeadersReceived` 只为回环地址补齐 CORS 头（并把预检 `OPTIONS` 的 405 改写为 204），没有关闭 `webSecurity`。若直连仍被拦截，`src/renderer/api/local.ts` 会自动回落到 preload 暴露的 `window.api.local`（由主进程带 token 转发），保证界面不会白屏。

## 开发

```powershell
# 先启动本地后端（另开终端）
python -m uvicorn app.main:app --app-dir win_py --port 8765

# 再启动桌面端
cd win_app
$env:ELECTRON_SKIP_BINARY_DOWNLOAD='1'
npm install
npm run dev
```

开发模式默认连接 `http://127.0.0.1:8765`，可用 `WINPY_URL` 覆盖。

## 验证

```powershell
npm test -- --run
npx tsc --noEmit
npm run build
```

`npm run build` 产物在 `out/`，不提交到仓库。

## 生产 sidecar

打包后的应用会调用 `win_py.exe`（优先查找 `resources/win_py/win_py.exe`），用系统随机空闲端口启动，轮询 `/health` 成功后开窗；应用退出时 kill 子进程。渲染层图片通过自定义协议 `local-asset://project/<projectId>/<相对路径>` 读取，只允许访问 `books/<projectId>/` 内的文件。

## 目录

```
src/main/       主进程：窗口、sidecar 管理、IPC 与资源协议
src/preload/    contextBridge 白名单
src/renderer/   React 页面与 API 客户端
src/shared/     主进程 / preload / 渲染层共享类型
```
