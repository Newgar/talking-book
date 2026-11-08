import type { Book, CoverUpdatePayload } from '../../shared/types'

/** 封面最多引用 4 个角色。 */
export const MAX_COVER_CHARACTERS = 4
/** 封面至少需要 1 个角色。 */
export const MIN_COVER_CHARACTERS = 1

/** 编辑器封面草稿：标题仍写回 meta，其余字段落在 cover。 */
export interface CoverDraft {
  titleCn: string
  titleEn: string
  visualDescription: string
  characterIds: string[]
}

/** 去掉空值、去重并截断到上限。 */
function normalizeIds(ids: string[] | undefined, max = MAX_COVER_CHARACTERS): string[] {
  const unique = Array.from(
    new Set((ids ?? []).map((item) => (typeof item === 'string' ? item.trim() : '')).filter(Boolean))
  )
  return unique.slice(0, Math.max(1, max))
}

function sameIds(left: string[], right: string[]): boolean {
  if (left.length !== right.length) return false
  return left.every((item, index) => item === right[index])
}

/** book.json → 封面草稿；兼容缺少 cover 的旧数据。 */
export function toCoverDraft(book: Book): CoverDraft {
  const cover = book.cover
  return {
    titleCn: book.meta?.title_cn || '',
    titleEn: book.meta?.title_en || '',
    visualDescription: cover?.visual_description || '',
    characterIds: normalizeIds(cover?.character_ids)
  }
}

/** 勾选/取消封面角色；新增时受 max 限制，取消始终允许。 */
export function toggleCoverCharacterId(
  ids: string[],
  id: string,
  max: number = MAX_COVER_CHARACTERS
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

/** 校验封面角色数量，返回可直接展示的中文提示；通过时返回空字符串。 */
export function validateCoverCharacters(ids: string[]): string {
  const count = ids.filter(Boolean).length
  if (count < MIN_COVER_CHARACTERS) {
    return `封面至少需要选择 ${MIN_COVER_CHARACTERS} 个角色`
  }
  if (count > MAX_COVER_CHARACTERS) {
    return `封面最多选择 ${MAX_COVER_CHARACTERS} 个角色`
  }
  return ''
}

/**
 * 草稿 → PUT cover 请求：只提交与 `book.meta` / `book.cover` 不同的字段。
 * 完全没有修改时返回空对象。
 */
export function coverDraftToPayload(draft: CoverDraft, book: Book): CoverUpdatePayload {
  const payload: CoverUpdatePayload = {}
  const cover = book.cover

  const titleCn = draft.titleCn.trim()
  const titleEn = draft.titleEn.trim()
  const visualDescription = draft.visualDescription.trim()
  const characterIds = normalizeIds(draft.characterIds)

  if (titleCn !== (book.meta?.title_cn || '')) payload.title_cn = titleCn
  if (titleEn !== (book.meta?.title_en || '')) payload.title_en = titleEn
  if (visualDescription !== (cover?.visual_description || '')) {
    payload.visual_description = visualDescription
  }
  if (!sameIds(characterIds, normalizeIds(cover?.character_ids))) {
    payload.character_ids = characterIds
  }

  return payload
}
