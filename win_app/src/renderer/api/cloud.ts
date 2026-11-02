export class CloudApiError extends Error {
  readonly status: number

  constructor(message: string, status = 0) {
    super(message)
    this.name = 'CloudApiError'
    this.status = status
  }
}

export function normalizeCloudBaseUrl(raw: string): string {
  const value = (raw || '').trim().replace(/\/+$/, '')
  if (!/^https?:\/\/[^\s]+$/i.test(value)) {
    throw new CloudApiError('云端地址必须以 http:// 或 https:// 开头')
  }
  return value
}

export interface CloudCheckResult {
  ok: boolean
  message: string
}

/**
 * 云端只做连通性探测。业务请求（登录、任务、积分）都走 win_py 代理，
 * 渲染层不直接持有 JWT。
 */
export async function checkCloudConnection(
  baseUrl: string,
  fetchFn: typeof fetch = fetch
): Promise<CloudCheckResult> {
  let target: string
  try {
    target = normalizeCloudBaseUrl(baseUrl)
  } catch (error) {
    return {
      ok: false,
      message: error instanceof Error ? error.message : '云端地址不合法'
    }
  }

  try {
    const response = await fetchFn(`${target}/health`, {
      signal: AbortSignal.timeout(5_000),
      headers: { Accept: 'application/json' }
    })
    if (!response.ok) {
      return { ok: false, message: `云端返回 HTTP ${response.status}，请检查地址` }
    }
    const data = (await response.json().catch(() => null)) as
      | { mock_providers?: boolean }
      | null
    if (data?.mock_providers) {
      return { ok: true, message: '云端连接正常（Mock 模型模式）' }
    }
    return { ok: true, message: '云端连接正常' }
  } catch {
    return { ok: false, message: '无法连接云端，请检查地址、网络或云端服务是否启动' }
  }
}
