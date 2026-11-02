/** 新建绘本时角色数量限制：至少 1 个，最多 5 个。 */
export const MIN_SELECTED_CHARACTERS = 1
export const MAX_SELECTED_CHARACTERS = 5

export interface ToggleCharacterResult {
  selected: string[]
  /** 超过上限时的中文提示；正常增删为空字符串。 */
  message: string
  added: boolean
}

export interface AddCharactersResult {
  selected: string[]
  /** 本次真正加入的角色 id（按传入顺序，已去重）。 */
  added: string[]
  /** 因超过上限而未加入的角色 id。 */
  rejected: string[]
}

/**
 * 批量加入角色：自动跳过已选与重复 id，超过上限的部分放进 rejected。
 * 用于「从库中选」弹窗的确认操作。
 */
export function addCharacters(
  current: string[],
  characterIds: string[],
  max = MAX_SELECTED_CHARACTERS
): AddCharactersResult {
  const selected = [...current]
  const added: string[] = []
  const rejected: string[] = []

  for (const characterId of characterIds) {
    if (!characterId) continue
    if (selected.includes(characterId)) continue
    if (selected.length >= max) {
      rejected.push(characterId)
      continue
    }
    selected.push(characterId)
    added.push(characterId)
  }

  return { selected, added, rejected }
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
