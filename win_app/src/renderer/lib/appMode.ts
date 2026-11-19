import type { SystemInfo } from '../../shared/types'

/** 云端多用户（win_py 代理账户/计费）或单用户本地模型（standalone）。 */
export type AppMode = 'cloud' | 'local'

/** 探测失败或接口缺失时统一按云端处理，保证旧版 win_py 行为不变。 */
export const DEFAULT_APP_MODE: AppMode = 'cloud'

export function resolveAppMode(info: SystemInfo | null | undefined): AppMode {
  return info?.mode === 'local' ? 'local' : DEFAULT_APP_MODE
}

export function isCloudMode(mode: AppMode | null | undefined): boolean {
  return mode !== 'local'
}

/** 是否还需要做“本机账户已绑定”的拦截；单用户模式永远不需要。 */
export function shouldRequireAccount(info: SystemInfo | null | undefined): boolean {
  if (!info) return true
  if (info.mode === 'local') return false
  return info.capabilities?.account !== false
}

/**
 * 读取 `/system/info` 并吞掉失败：旧版 win_py 返回 404 时视为云端模式，
 * 避免因为新增接口导致应用启动失败。
 */
export async function readSystemInfo(
  loader: () => Promise<SystemInfo>
): Promise<SystemInfo | null> {
  try {
    return await loader()
  } catch {
    return null
  }
}
