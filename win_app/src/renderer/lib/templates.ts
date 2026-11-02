import type { TemplateInfo } from '../../shared/types'

/** 后端已经过滤过，这里只做兜底：任何文件名 / id / 名称带 clean 的模板都不展示。 */
const CLEAN_PATTERN = /clean/i

export function isVisibleTemplate(
  template: Pick<TemplateInfo, 'id' | 'name' | 'page_template' | 'cover_templates'>
): boolean {
  const labels = [
    template.id,
    template.name,
    template.page_template,
    ...(template.cover_templates ?? [])
  ]
  return labels.every((label) => !CLEAN_PATTERN.test(String(label || '').trim()))
}

export function visibleTemplates(templates: TemplateInfo[]): TemplateInfo[] {
  return templates.filter(isVisibleTemplate)
}
