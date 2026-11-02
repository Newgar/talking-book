import type { ApiBridge } from '../shared/types'

export {}

declare global {
  interface Window {
    api?: ApiBridge
    /**
     * 浏览器直接调试时的兜底注入（preload 不可用）。
     * Electron 内优先使用 window.api.meta.token / window.api.meta.localBaseUrl。
     */
    __LOCAL_TOKEN__?: string
    __LOCAL_BASE_URL__?: string
  }
}
