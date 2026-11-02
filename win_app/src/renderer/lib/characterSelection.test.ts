import { describe, expect, it } from 'vitest'
import {
  MAX_SELECTED_CHARACTERS,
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
