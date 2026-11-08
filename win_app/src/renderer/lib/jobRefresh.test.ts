import { describe, expect, it } from 'vitest'
import { nextRefreshDone } from './jobRefresh'

describe('nextRefreshDone', () => {
  it('页码数组增长时返回新的完成页数', () => {
    expect(nextRefreshDone(0, { pages_done: [1] })).toBe(1)
    expect(nextRefreshDone(1, { pages_done: [1, 2, 3] })).toBe(3)
  })

  it('数量增长时返回新的完成页数', () => {
    expect(nextRefreshDone(0, { pages_done: 2 })).toBe(2)
    expect(nextRefreshDone(2, { pages_done: 5 })).toBe(5)
  })

  it('未增长时保持原值（含持平与回退）', () => {
    expect(nextRefreshDone(3, { pages_done: [1, 2, 3] })).toBe(3)
    expect(nextRefreshDone(3, { pages_done: 3 })).toBe(3)
    expect(nextRefreshDone(5, { pages_done: 2 })).toBe(5)
    expect(nextRefreshDone(0, { pages_done: 0 })).toBe(0)
  })

  it('缺失或非法字段时保持原值', () => {
    expect(nextRefreshDone(2, {})).toBe(2)
    expect(nextRefreshDone(2, { pages_done: undefined })).toBe(2)
    expect(nextRefreshDone(2, { pages_done: Number.NaN })).toBe(2)
  })
})
