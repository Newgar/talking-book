import { describe, expect, expectTypeOf, it } from 'vitest'
import type { Book, BookMeta } from './types'

/** 旧书没有 meta.theme，类型上也必须是可选的。 */
const LEGACY_META: BookMeta = {
  id: 'book-1',
  title_cn: '佩奇去动物园',
  title_en: 'Peppa Goes to the Zoo',
  page_count: 12,
  template_id: 'peppa-zoo',
  template_version: 1,
  style_id: 'default',
  art_style: { id: '3d', name: '3D' },
  created_at: '2026-01-01T00:00:00Z'
}

describe('BookMeta.theme', () => {
  it('旧书可以不带故事主题', () => {
    expect(LEGACY_META.theme).toBeUndefined()
    expectTypeOf(LEGACY_META.theme).toEqualTypeOf<string | undefined>()
  })

  it('保留后端写入的故事主题', () => {
    const book = {
      schema_version: 4,
      meta: { ...LEGACY_META, theme: '佩奇和家人去动物园认识大象和长颈鹿' },
      style: {},
      characters: [],
      cover: {
        character_ids: [],
        visual_description: '',
        image_prompt: '',
        image: '',
        status: { image: 'pending' }
      },
      pages: []
    } satisfies Book

    expect(book.meta.theme).toBe('佩奇和家人去动物园认识大象和长颈鹿')
  })
})
