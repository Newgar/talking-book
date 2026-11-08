import type {
  ArtStyle,
  BookCharacter,
  CoverUpdatePayload,
  OutlinePayload,
  ProjectCreatePayload
} from '../../shared/types'

/** 故事主题长度：与后端 OutlineGenerateRequest 的 1–500 对齐，并要求至少 20 字。 */
export const THEME_MIN_LENGTH = 20
export const THEME_MAX_LENGTH = 500

/** 校验故事主题，返回可直接展示的中文提示；通过时返回空字符串。 */
export function validateTheme(theme: string): string {
  const length = theme.trim().length
  if (length === 0) return '请填写故事主题'
  if (length < THEME_MIN_LENGTH) {
    return `故事主题至少 ${THEME_MIN_LENGTH} 个字（当前 ${length} 字）`
  }
  if (length > THEME_MAX_LENGTH) {
    return `故事主题最多 ${THEME_MAX_LENGTH} 个字（当前 ${length} 字）`
  }
  return ''
}

export interface CreateBookInput {
  theme: string
  pageCount: number
  templateId: string
  templateVersion: number
  styleId: string
  artStyle: ArtStyle
  characters: BookCharacter[]
}

/** 创建项目 payload：标题交给大纲生成，不在创建时提交。 */
export function buildProjectPayload(input: CreateBookInput): ProjectCreatePayload {
  return {
    theme: input.theme.trim(),
    page_count: input.pageCount,
    template_id: input.templateId,
    template_version: input.templateVersion,
    style_id: input.styleId,
    art_style: {
      id: input.artStyle.id,
      name: input.artStyle.name,
      prompt: input.artStyle.prompt ?? ''
    },
    characters: input.characters
  }
}

export interface OutlineInput {
  theme: string
  pageCount: number
  characterIds: string[]
}

/** 大纲生成 payload：主题与角色决定标题、封面和分页内容。 */
export function buildOutlinePayload(input: OutlineInput): OutlinePayload {
  return {
    theme: input.theme.trim(),
    page_count: input.pageCount,
    character_ids: [...input.characterIds]
  }
}

export interface CoverDraft {
  titleCn: string
  titleEn: string
  visualDescription: string
}

/** 只把改动过的封面字段放进 payload；完全没有修改时返回 null。 */
export function buildCoverUpdatePayload(
  original: CoverDraft,
  draft: CoverDraft
): CoverUpdatePayload | null {
  const payload: CoverUpdatePayload = {}
  const titleCn = draft.titleCn.trim()
  const titleEn = draft.titleEn.trim()
  const visualDescription = draft.visualDescription.trim()

  if (titleCn !== original.titleCn) payload.title_cn = titleCn
  if (titleEn !== original.titleEn) payload.title_en = titleEn
  if (visualDescription !== original.visualDescription) {
    payload.visual_description = visualDescription
  }

  return Object.keys(payload).length > 0 ? payload : null
}
