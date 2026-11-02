import { asList, request } from './client'
import type { AdminUser, UsageEntry, UsageStat, WalletTxn } from '../types'

export interface Paged<T> {
  items: T[]
  total: number
}

function toPaged<T>(data: unknown, key: string): Paged<T> {
  const items = asList<T>(data, key)
  const record = data && typeof data === 'object' ? (data as Record<string, unknown>) : null
  const total = typeof record?.total === 'number' ? record.total : items.length
  return { items, total }
}

/** 拉取用户列表（含积分、new-api 令牌与累计用量）。 */
export async function fetchUsers(limit = 200, offset = 0): Promise<AdminUser[]> {
  const data = await request<unknown>(`/admin/users?limit=${limit}&offset=${offset}`)
  return asList<AdminUser>(data, 'users')
}

/** 管理员调整积分，正负均可，备注写入钱包流水。 */
export async function adjustUserPoints(
  userId: number,
  amount: number,
  note: string,
): Promise<void> {
  await request(`/admin/users/${userId}/points`, {
    method: 'POST',
    body: JSON.stringify({ amount, note }),
  })
}

export interface WalletQuery {
  userId?: number | null
  limit?: number
  offset?: number
}

export function buildWalletPath(query: WalletQuery = {}): string {
  const params = new URLSearchParams()
  if (query.userId !== undefined && query.userId !== null) {
    params.set('user_id', String(query.userId))
  }
  params.set('limit', String(query.limit ?? 50))
  params.set('offset', String(query.offset ?? 0))
  return `/admin/wallet?${params.toString()}`
}

/** 钱包流水（充值 / 消费 / 调整）。 */
export async function fetchWallet(query: WalletQuery = {}): Promise<Paged<WalletTxn>> {
  const data = await request<unknown>(buildWalletPath(query))
  return toPaged<WalletTxn>(data, 'items')
}

export interface UsageQuery {
  userId?: number | null
  modality?: string
  from?: string
  to?: string
  limit?: number
  offset?: number
}

export function buildUsagePath(query: UsageQuery = {}): string {
  const params = new URLSearchParams()
  if (query.userId !== undefined && query.userId !== null) {
    params.set('user_id', String(query.userId))
  }
  if (query.modality) {
    params.set('modality', query.modality)
  }
  if (query.from) {
    params.set('from', query.from)
  }
  if (query.to) {
    params.set('to', query.to)
  }
  params.set('limit', String(query.limit ?? 50))
  params.set('offset', String(query.offset ?? 0))
  return `/admin/usage?${params.toString()}`
}

/** 用量明细。 */
export async function fetchUsage(query: UsageQuery = {}): Promise<Paged<UsageEntry>> {
  const data = await request<unknown>(buildUsagePath(query))
  return toPaged<UsageEntry>(data, 'items')
}

/** 按天 / 模态聚合的用量统计。 */
export async function fetchUsageStats(days = 7): Promise<UsageStat[]> {
  const data = await request<unknown>(`/admin/usage/stats?days=${days}`)
  return asList<UsageStat>(data, 'items')
}
