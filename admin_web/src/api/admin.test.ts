import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  adjustUserPoints,
  buildUsagePath,
  buildWalletPath,
  fetchUsage,
  fetchUsageStats,
  fetchUsers,
  fetchWallet,
} from './admin'
import { API_BASE, setUnauthorizedHandler } from './client'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response
}

describe('admin api', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.unstubAllGlobals()
    setUnauthorizedHandler(() => undefined)
  })

  it('用量查询路径携带用户、模态、时间范围与分页参数', () => {
    expect(
      buildUsagePath({
        userId: 3,
        modality: 'image',
        from: '2026-10-01',
        to: '2026-11-01',
        limit: 20,
        offset: 40,
      }),
    ).toBe(
      '/admin/usage?user_id=3&modality=image&from=2026-10-01&to=2026-11-01&limit=20&offset=40',
    )

    expect(buildUsagePath()).toBe('/admin/usage?limit=50&offset=0')
  })

  it('钱包查询路径支持按用户筛选', () => {
    expect(buildWalletPath({ userId: 8, limit: 50, offset: 0 })).toBe(
      '/admin/wallet?user_id=8&limit=50&offset=0',
    )
    expect(buildWalletPath({ userId: null })).toBe('/admin/wallet?limit=50&offset=0')
  })

  it('拉取用户列表并保留积分、new-api 令牌与累计用量', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        total: 1,
        users: [
          {
            id: 1,
            nickname: '点读书用户1',
            role: 'user',
            points_balance: 860,
            newapi_token_id: 12,
            device_id_masked: 'abcd****wxyz',
            usage_total_points: 140,
            usage_total_calls: 7,
            created_at: '2026-11-01T08:00:00Z',
          },
        ],
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const users = await fetchUsers()

    expect(users).toHaveLength(1)
    expect(users[0]).toMatchObject({
      points_balance: 860,
      newapi_token_id: 12,
      usage_total_points: 140,
      usage_total_calls: 7,
    })

    const [url] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe(`${API_BASE}/admin/users?limit=200&offset=0`)
  })

  it('拉取用量明细并解析 items 与 total', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        total: 1,
        items: [
          {
            id: 11,
            user_id: 3,
            task_id: 'task-1',
            modality: 'image',
            model: 'gpt-image-1',
            qty: 2,
            points: 6,
            prompt_tokens: 0,
            completion_tokens: 0,
            created_at: '2026-11-02T10:00:00Z',
          },
        ],
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await fetchUsage({ userId: 3, modality: 'image', limit: 20, offset: 0 })

    expect(result.total).toBe(1)
    expect(result.items).toHaveLength(1)
    expect(result.items[0]).toMatchObject({ modality: 'image', points: 6, model: 'gpt-image-1' })

    const [url] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe(`${API_BASE}/admin/usage?user_id=3&modality=image&limit=20&offset=0`)
  })

  it('拉取 7 天用量统计', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        days: 7,
        items: [
          { date: '2026-11-01', modality: 'text', calls: 2, points: 4, prompt_tokens: 10, completion_tokens: 20 },
          { date: '2026-11-02', modality: 'image', calls: 1, points: 6, prompt_tokens: 0, completion_tokens: 0 },
        ],
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const stats = await fetchUsageStats()

    expect(stats).toHaveLength(2)
    expect(stats[1]).toMatchObject({ date: '2026-11-02', modality: 'image', calls: 1, points: 6 })

    const [url] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe(`${API_BASE}/admin/usage/stats?days=7`)
  })

  it('调整积分时提交正负金额与备注', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ points_balance: 90 }))
    vi.stubGlobal('fetch', fetchMock)

    await adjustUserPoints(5, -10, '人工补扣')

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe(`${API_BASE}/admin/users/5/points`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ amount: -10, note: '人工补扣' })
  })

  it('钱包流水兼容后端 ledger 字段', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        total: 1,
        ledger: [
          {
            id: 1,
            user_id: 5,
            type: 'recharge',
            amount_points: 100,
            points_after: 100,
            note: '活动赠送',
            created_at: '2026-11-02T09:00:00Z',
          },
        ],
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await fetchWallet({ userId: 5 })

    expect(result.total).toBe(1)
    expect(result.items[0]).toMatchObject({ type: 'recharge', amount_points: 100, note: '活动赠送' })
  })
})
