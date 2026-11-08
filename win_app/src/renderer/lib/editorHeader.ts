import type { Book, TemplateInfo } from '../../shared/types'

/** 编辑器页头显示的标题，跟随封面标题草稿实时变化。 */
export interface HeaderTitle {
  titleCn: string
  titleEn: string
}

/** book.meta → 页头标题初值；书还没加载时返回空串。 */
export function headerTitleFromBook(
  book: Pick<Book, 'meta'> | null | undefined
): HeaderTitle {
  return {
    titleCn: book?.meta?.title_cn || '',
    titleEn: book?.meta?.title_en || ''
  }
}

/** 模板列表 → id 到中文名的映射；忽略空 id / 空名称。 */
export function templateNameMap(
  templates: ReadonlyArray<Pick<TemplateInfo, 'id' | 'name'>> | null | undefined
): Record<string, string> {
  const map: Record<string, string> = {}
  for (const template of templates ?? []) {
    const id = (template?.id || '').trim()
    const name = (template?.name || '').trim()
    if (id && name) map[id] = name
  }
  return map
}

/** 优先显示模板中文名；未命中（例如模板列表加载失败）时回退 template_id。 */
export function templateDisplayName(
  templateId: string,
  names: Record<string, string> | null | undefined
): string {
  const id = (templateId || '').trim()
  if (!id) return ''
  const name = (names?.[id] || '').trim()
  return name || id
}

/** 页头描述：英文标题（可为空）· 页数 · 模板显示名。 */
export function editorDescription({
  titleEn,
  pageCount,
  templateId,
  templateName
}: {
  titleEn: string
  pageCount: number
  templateId: string
  templateName?: string
}): string {
  const english = (titleEn || '').trim() || '未填写英文标题'
  const template = (templateName || '').trim() || (templateId || '').trim()
  return `${english} · ${pageCount} 页 · 模板 ${template}`
}
