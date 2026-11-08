import type { BookPage, PageUpdatePayload } from '../../shared/types'

/** 每页最多引用 4 个角色。 */
export const MAX_PAGE_CHARACTERS = 4

/** 编辑器单页草稿：只包含 v3 里可编辑的字段。 */
export interface PageDraft {
  characterIds: string[]
  wordCn: string
  wordEn: string
  transcriptCn: string
  visualDescription: string
}

/** v3 页面 → 草稿；兼容缺少 v3 字段的旧数据。 */
export function toPageDraft(page: BookPage): PageDraft {
  const ids = Array.isArray(page.character_ids) ? page.character_ids : []
  return {
    characterIds: ids.filter((item) => Boolean(item)).slice(0, MAX_PAGE_CHARACTERS),
    wordCn: page.word_cn || '',
    wordEn: page.word_en || '',
    transcriptCn: page.transcript_cn || '',
    visualDescription: page.visual_description || ''
  }
}

/** 草稿 → 保存请求：只提交 v3 字段。 */
export function pageDraftToPayload(draft: PageDraft): PageUpdatePayload {
  return {
    character_ids: draft.characterIds
      .map((item) => item.trim())
      .filter(Boolean)
      .slice(0, MAX_PAGE_CHARACTERS),
    word_cn: draft.wordCn.trim(),
    word_en: draft.wordEn.trim(),
    transcript_cn: draft.transcriptCn.trim(),
    visual_description: draft.visualDescription.trim()
  }
}

/** 勾选/取消角色；新增时受 max 限制，取消始终允许。 */
export function toggleCharacterId(
  ids: string[],
  id: string,
  max: number = MAX_PAGE_CHARACTERS
): string[] {
  const target = (id || '').trim()
  const unique = Array.from(new Set(ids.filter(Boolean)))
  if (!target) return unique

  const index = unique.indexOf(target)
  if (index >= 0) {
    unique.splice(index, 1)
    return unique
  }
  if (unique.length >= Math.max(1, max)) return unique
  return [...unique, target]
}
