import { describe, expect, it } from 'vitest'
import type { TemplateInfo } from '../../shared/types'
import { isVisibleTemplate, visibleTemplates } from './templates'

function template(overrides: Partial<TemplateInfo>): TemplateInfo {
  return {
    id: 'peppa-zoo',
    name: 'peppa-zoo',
    version: 1,
    sha256: 'a'.repeat(64),
    page_template: 'template.docx',
    cover_templates: ['template.docx'],
    style_id: 'default',
    ...overrides
  }
}

describe('模板过滤', () => {
  it('过滤 page_template 或封面文件名含 clean 的模板', () => {
    const list = [
      template({ id: 'good', name: 'good', page_template: 'template.docx' }),
      template({
        id: 'bad-page',
        name: 'bad-page',
        page_template: 'template_clean.docx'
      }),
      template({
        id: 'bad-cover',
        name: 'bad-cover',
        page_template: 'template.docx',
        cover_templates: ['cover_clean.png']
      })
    ]

    expect(visibleTemplates(list).map((item) => item.id)).toEqual(['good'])
  })

  it('id / 名称含 clean 也视为内部模板', () => {
    expect(isVisibleTemplate(template({ id: 'draft-clean', name: 'draft-clean' }))).toBe(false)
    expect(isVisibleTemplate(template({ id: 'peppa-zoo', name: '佩奇动物园' }))).toBe(true)
  })
})
