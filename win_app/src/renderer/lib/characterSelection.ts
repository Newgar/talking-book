/** 新建绘本时角色数量限制：至少 1 个，最多 5 个。 */
export const MIN_SELECTED_CHARACTERS = 1
export const MAX_SELECTED_CHARACTERS = 5

export interface ToggleCharacterResult {
  selected: string[]
  /** 超过上限时的中文提示；正常增删为空字符串。 */
  message: string
  added: boolean
}

/** 勾选 / 取消角色；超过上限时不加入并返回提示。 */
export function toggleCharacterSelection(
  current: string[],
  characterId: string,
  max = MAX_SELECTED_CHARACTERS
): ToggleCharacterResult {
  if (current.includes(characterId)) {
    return { selected: current.filter((item) => item !== characterId), message: '', added: false }
  }
  if (current.length >= max) {
    return { selected: [...current], message: `最多只能选择 ${max} 个角色`, added: false }
  }
  return { selected: [...current, characterId], message: '', added: true }
}

export function validateSelectedCharacters(selected: string[]): string {
  if (selected.length < MIN_SELECTED_CHARACTERS) return '请至少选择一个角色'
  if (selected.length > MAX_SELECTED_CHARACTERS) {
    return `最多只能选择 ${MAX_SELECTED_CHARACTERS} 个角色`
  }
  return ''
}
