export interface DateRange {
  /** YYYY-MM-DD（含当天）。 */
  from?: string
  /** YYYY-MM-DD（含当天）。 */
  to?: string
}

export interface PageResult<T> {
  items: T[]
  page: number
  pages: number
  total: number
}

function startOfDay(value?: string): number | null {
  if (!value) return null
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim())
  if (!match) return null
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), 0, 0, 0, 0)
  return Number.isNaN(date.getTime()) ? null : date.getTime()
}

function endOfDay(value?: string): number | null {
  const start = startOfDay(value)
  return start === null ? null : start + 24 * 60 * 60 * 1000 - 1
}

function createdAtTime(value?: string): number | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.getTime()
}

/** 按 `created_at` 过滤，起止日期都包含当天；筛选开启时无有效时间的条目不计入。 */
export function filterByDateRange<T extends { created_at?: string }>(
  items: T[],
  range: DateRange
): T[] {
  const from = startOfDay(range.from)
  const to = endOfDay(range.to)
  if (from === null && to === null) return items
  return items.filter((item) => {
    const time = createdAtTime(item.created_at)
    if (time === null) return false
    if (from !== null && time < from) return false
    if (to !== null && time > to) return false
    return true
  })
}

/** 纯前端分页；页码自动收敛到 1..pages，空列表也有第 1 页。 */
export function paginateItems<T>(items: T[], page: number, pageSize: number): PageResult<T> {
  const size = Math.max(1, Math.floor(pageSize) || 1)
  const total = items.length
  const pages = Math.max(1, Math.ceil(total / size))
  const current = Math.min(Math.max(1, Math.floor(page) || 1), pages)
  const start = (current - 1) * size
  return { items: items.slice(start, start + size), page: current, pages, total }
}
