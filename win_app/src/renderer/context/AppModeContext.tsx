import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode
} from 'react'
import type { SystemInfo } from '../../shared/types'
import { systemApi } from '../api/local'
import { readSystemInfo, resolveAppMode, type AppMode } from '../lib/appMode'

export interface AppModeContextValue {
  info: SystemInfo | null
  mode: AppMode
  refresh: () => Promise<SystemInfo | null>
}

const AppModeContext = createContext<AppModeContextValue>({
  info: null,
  mode: 'cloud',
  refresh: async () => null
})

/**
 * 启动时读取 `/system/info`：
 * - 单用户 standalone 返回 local；
 * - 云端 win_py 返回 cloud；
 * - 旧版 win_py 没有该接口时按 cloud 兜底，保持原有账户流程。
 */
export function AppModeProvider({ children }: { children: ReactNode }) {
  const [info, setInfo] = useState<SystemInfo | null>(null)

  const refresh = useCallback(async () => {
    const next = await readSystemInfo(() => systemApi.info())
    setInfo(next)
    return next
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const value = useMemo<AppModeContextValue>(
    () => ({ info, mode: resolveAppMode(info), refresh }),
    [info, refresh]
  )

  return <AppModeContext.Provider value={value}>{children}</AppModeContext.Provider>
}

export function useAppMode(): AppModeContextValue {
  return useContext(AppModeContext)
}
