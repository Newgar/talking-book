import { describe, expect, it } from 'vitest'
import type { SystemInfo } from '../../shared/types'
import {
  isCloudMode,
  readSystemInfo,
  resolveAppMode,
  shouldRequireAccount
} from './appMode'

const CLOUD_INFO: SystemInfo = {
  mode: 'cloud',
  version: '1.0.0',
  capabilities: {
    account: true,
    billing: true,
    model_config: false,
    cloud_settings: true
  }
}

const LOCAL_INFO: SystemInfo = {
  mode: 'local',
  version: '1.0.0',
  capabilities: {
    account: false,
    billing: false,
    model_config: true,
    cloud_settings: false
  }
}

describe('resolveAppMode', () => {
  it('云端信息解析为 cloud', () => {
    expect(resolveAppMode(CLOUD_INFO)).toBe('cloud')
    expect(isCloudMode(resolveAppMode(CLOUD_INFO))).toBe(true)
  })

  it('单用户信息解析为 local', () => {
    expect(resolveAppMode(LOCAL_INFO)).toBe('local')
    expect(isCloudMode(resolveAppMode(LOCAL_INFO))).toBe(false)
  })

  it('接口失败（info 为空）默认按云端处理，兼容旧版 win_py', () => {
    expect(resolveAppMode(null)).toBe('cloud')
    expect(resolveAppMode(undefined)).toBe('cloud')
    expect(isCloudMode('cloud')).toBe(true)
    expect(isCloudMode(null)).toBe(true)
  })
})

describe('shouldRequireAccount', () => {
  it('云端模式需要账户', () => {
    expect(shouldRequireAccount(CLOUD_INFO)).toBe(true)
  })

  it('单用户模式不要求账户', () => {
    expect(shouldRequireAccount(LOCAL_INFO)).toBe(false)
  })

  it('系统信息缺失时保持旧的账户拦截行为', () => {
    expect(shouldRequireAccount(null)).toBe(true)
    expect(shouldRequireAccount(undefined)).toBe(true)
  })

  it('云端关闭 account 能力时不再拦截', () => {
    expect(
      shouldRequireAccount({
        ...CLOUD_INFO,
        capabilities: { ...CLOUD_INFO.capabilities, account: false }
      })
    ).toBe(false)
  })
})

describe('readSystemInfo', () => {
  it('成功时原样返回后端信息', async () => {
    await expect(readSystemInfo(async () => LOCAL_INFO)).resolves.toEqual(LOCAL_INFO)
  })

  it('旧接口 404 时返回 null，再由 resolveAppMode 兜底云端', async () => {
    const info = await readSystemInfo(async () => {
      throw new Error('本地请求失败（HTTP 404）')
    })
    expect(info).toBeNull()
    expect(resolveAppMode(info)).toBe('cloud')
    expect(shouldRequireAccount(info)).toBe(true)
  })
})
