import { describe, expect, it } from 'vitest'
import type { Book } from '../../shared/types'
import {
  editorDescription,
  headerTitleFromBook,
  templateDisplayName,
  templateNameMap
} from './editorHeader'

function bookOf(meta: Partial<Book['meta']> = {}): Pick<Book, 'meta'> {
  return {
    meta: {
      id: 'book-1',
      title_cn: '动物园的一天',
      title_en: 'A Day at the Zoo',
      page_count: 12,
      template_id: 'peppa-zoo',
      template_version: 1,
      style_id: 'default',
      art_style: { id: '3d', name: '3D' },
      created_at: '2026-01-01T00:00:00Z',
      ...meta
    }
  }
}

describe('编辑器页头标题初值', () => {
  it('取 book.meta 里的中英文标题', () => {
    expect(headerTitleFromBook(bookOf())).toEqual({
      titleCn: '动物园的一天',
      titleEn: 'A Day at the Zoo'
    })
  })

  it('书未加载或标题为空时返回空串，由界面决定兜底文案', () => {
    expect(headerTitleFromBook(null)).toEqual({ titleCn: '', titleEn: '' })
    expect(headerTitleFromBook(bookOf({ title_cn: '', title_en: '' }))).toEqual({
      titleCn: '',
      titleEn: ''
    })
  })
})

describe('模板显示名', () => {
  it('按模板 id 建立中文名映射', () => {
    expect(
      templateNameMap([
        { id: 'peppa-zoo', name: '佩奇动物园' },
        { id: 'cute-animal', name: '可爱动物' }
      ])
    ).toEqual({ 'peppa-zoo': '佩奇动物园', 'cute-animal': '可爱动物' })
  })

  it('忽略空 id 与空名称，避免把空串写进映射', () => {
    expect(
      templateNameMap([
        { id: '', name: '空 id' },
        { id: 'empty-name', name: '   ' }
      ])
    ).toEqual({})
    expect(templateNameMap(null)).toEqual({})
  })

  it('命中映射时显示模板名，未命中或映射缺失时回退 template_id', () => {
    const names = templateNameMap([{ id: 'peppa-zoo', name: '佩奇动物园' }])
    expect(templateDisplayName('peppa-zoo', names)).toBe('佩奇动物园')
    expect(templateDisplayName('unknown', names)).toBe('unknown')
    expect(templateDisplayName('peppa-zoo', {})).toBe('peppa-zoo')
    expect(templateDisplayName('peppa-zoo', null)).toBe('peppa-zoo')
  })
})

describe('页头描述', () => {
  it('英文标题与模板中文名一起展示', () => {
    expect(
      editorDescription({
        titleEn: 'A Day at the Zoo',
        pageCount: 12,
        templateId: 'peppa-zoo',
        templateName: '佩奇动物园'
      })
    ).toBe('A Day at the Zoo · 12 页 · 模板 佩奇动物园')
  })

  it('英文标题为空用兜底文案，模板名为空回退 template_id', () => {
    expect(
      editorDescription({
        titleEn: '   ',
        pageCount: 8,
        templateId: 'peppa-zoo',
        templateName: ''
      })
    ).toBe('未填写英文标题 · 8 页 · 模板 peppa-zoo')
  })
})
