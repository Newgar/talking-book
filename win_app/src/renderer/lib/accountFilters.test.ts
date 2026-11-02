import { describe, expect, it } from 'vitest'
import { filterByDateRange, paginateItems } from './accountFilters'

const rows = [
  { id: 1, created_at: '2026-11-01T23:59:59' },
  { id: 2, created_at: '2026-11-02T00:00:00' },
  { id: 3, created_at: '2026-11-02T12:00:00' },
  { id: 4, created_at: '2026-11-03T00:00:01' },
  { id: 5, created_at: '' }
]

describe('账户日期筛选与前端分页', () => {
  it('按 created_at 过滤且起止日期都包含当天', () => {
    const filtered = filterByDateRange(rows, { from: '2026-11-02', to: '2026-11-02' })
    expect(filtered.map((item) => item.id)).toEqual([2, 3])
  })

  it('只填开始或结束日期时按单边过滤', () => {
    expect(filterByDateRange(rows, { from: '2026-11-03' }).map((item) => item.id)).toEqual([4])
    expect(filterByDateRange(rows, { to: '2026-11-01' }).map((item) => item.id)).toEqual([1])
    expect(filterByDateRange(rows, {})).toHaveLength(5)
  })

  it('分页返回当前页、总页数并自动收敛页码', () => {
    const page2 = paginateItems([1, 2, 3, 4, 5], 2, 2)
    expect(page2.items).toEqual([3, 4])
    expect(page2.page).toBe(2)
    expect(page2.pages).toBe(3)

    const clamped = paginateItems([1, 2, 3], 99, 2)
    expect(clamped.page).toBe(2)
    expect(clamped.items).toEqual([3])

    expect(paginateItems([], 1, 10)).toMatchObject({ items: [], page: 1, pages: 1, total: 0 })
  })
})
