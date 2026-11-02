import { describe, expect, it } from 'vitest'
import {
  MAX_SELECTED_CHARACTERS,
  addCharacters,
  toggleCharacterSelection,
  validateSelectedCharacters
} from './characterSelection'

describe('角色选择 1–5 个', () => {
  it('最多只能选 5 个，第 6 个不加入并给出中文提示', () => {
    const five = ['a', 'b', 'c', 'd', 'e']
    const result = toggleCharacterSelection(five, 'f')

    expect(MAX_SELECTED_CHARACTERS).toBe(5)
    expect(result.selected).toEqual(five)
    expect(result.added).toBe(false)
    expect(result.message).toBe('最多只能选择 5 个角色')
  })

  it('未选择时校验失败，选择后可取消且保持上限', () => {
    expect(validateSelectedCharacters([])).toBe('请至少选择一个角色')

    const added = toggleCharacterSelection([], 'a')
    expect(added.selected).toEqual(['a'])
    expect(added.message).toBe('')

    const removed = toggleCharacterSelection(added.selected, 'a')
    expect(removed.selected).toEqual([])
    expect(validateSelectedCharacters(removed.selected)).toBe('请至少选择一个角色')
  })
})

describe('批量加入角色', () => {
  it('按上限 5 加入，超出部分 rejected 且不加入', () => {
    const result = addCharacters(['a', 'b', 'c'], ['d', 'e', 'f'])

    expect(result.selected).toEqual(['a', 'b', 'c', 'd', 'e'])
    expect(result.added).toEqual(['d', 'e'])
    expect(result.rejected).toEqual(['f'])
  })

  it('重复选择去重，已选角色不会重复加入', () => {
    const result = addCharacters(['a'], ['a', 'b', 'b', 'c'])

    expect(result.selected).toEqual(['a', 'b', 'c'])
    expect(result.added).toEqual(['b', 'c'])
    expect(result.rejected).toEqual([])
  })

  it('支持自定义上限，全部超限时 selected 保持不变', () => {
    const result = addCharacters(['a', 'b'], ['c', 'd'], 2)

    expect(result.selected).toEqual(['a', 'b'])
    expect(result.added).toEqual([])
    expect(result.rejected).toEqual(['c', 'd'])
  })
})
