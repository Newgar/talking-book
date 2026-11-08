import { describe, expect, it } from 'vitest'
import type { Book } from '../../shared/types'
import {
  MAX_COVER_CHARACTERS,
  MIN_COVER_CHARACTERS,
  coverDraftToPayload,
  toCoverDraft,
  toggleCoverCharacterId,
  validateCoverCharacters
} from './coverDraft'

function makeBook(overrides: Partial<Book> = {}): Book {
  return {
    schema_version: 4,
    meta: {
      id: 'book-1',
      title_cn: '动物园的一天',
      title_en: 'A Day at the Zoo',
      page_count: 2,
      template_id: 'default',
      template_version: 1,
      style_id: 'default',
      art_style: { id: '3d', name: '3D', prompt: '3d render' },
      created_at: '2026-01-01'
    },
    style: {},
    characters: [
      { id: 'peppa', name_cn: '佩奇', name_en: 'Peppa' },
      { id: 'george', name_cn: '乔治', name_en: 'George' }
    ],
    cover: {
      character_ids: ['peppa', 'george'],
      visual_description: '佩奇和乔治在动物园门口',
      image_prompt: 'peppa and george at the zoo entrance',
      image: 'pages/000.png',
      status: { image: 'done' }
    },
    pages: [],
    ...overrides
  }
}

describe('toCoverDraft', () => {
  it('从 meta 与 cover 生成封面草稿', () => {
    expect(toCoverDraft(makeBook())).toEqual({
      titleCn: '动物园的一天',
      titleEn: 'A Day at the Zoo',
      visualDescription: '佩奇和乔治在动物园门口',
      characterIds: ['peppa', 'george']
    })
  })

  it('角色超过 4 个时只保留前 4 个', () => {
    const book = makeBook({
      cover: {
        ...makeBook().cover,
        character_ids: ['a', 'b', 'c', 'd', 'e']
      }
    })
    expect(toCoverDraft(book).characterIds).toEqual(['a', 'b', 'c', 'd'])
  })

  it('兼容缺少 cover 的旧数据', () => {
    const book = {
      ...makeBook(),
      cover: undefined
    } as unknown as Book

    expect(toCoverDraft(book)).toEqual({
      titleCn: '动物园的一天',
      titleEn: 'A Day at the Zoo',
      visualDescription: '',
      characterIds: []
    })
  })
})

describe('coverDraftToPayload', () => {
  it('没有修改时返回空对象', () => {
    const book = makeBook()
    expect(coverDraftToPayload(toCoverDraft(book), book)).toEqual({})
  })

  it('只提交发生变化的字段', () => {
    const book = makeBook()
    const payload = coverDraftToPayload(
      {
        titleCn: '消防站的一天',
        titleEn: 'A Day at the Fire Station',
        visualDescription: '佩奇站在消防站门口',
        characterIds: ['peppa']
      },
      book
    )

    expect(payload).toEqual({
      title_cn: '消防站的一天',
      title_en: 'A Day at the Fire Station',
      visual_description: '佩奇站在消防站门口',
      character_ids: ['peppa']
    })
  })

  it('只改标题时也提交标题字段', () => {
    const book = makeBook()
    const payload = coverDraftToPayload(
      { ...toCoverDraft(book), titleCn: '  新标题  ' },
      book
    )
    expect(payload).toEqual({ title_cn: '新标题' })
  })

  it('去掉首尾空格后与原文一致时不提交', () => {
    const book = makeBook()
    const payload = coverDraftToPayload(
      {
        titleCn: ' 动物园的一天 ',
        titleEn: ' A Day at the Zoo ',
        visualDescription: ' 佩奇和乔治在动物园门口 ',
        characterIds: ['peppa', 'george']
      },
      book
    )
    expect(payload).toEqual({})
  })

  it('角色顺序或数量变化时提交 character_ids', () => {
    const book = makeBook()
    expect(
      coverDraftToPayload({ ...toCoverDraft(book), characterIds: ['george', 'peppa'] }, book)
    ).toEqual({ character_ids: ['george', 'peppa'] })
    expect(
      coverDraftToPayload({ ...toCoverDraft(book), characterIds: ['peppa'] }, book)
    ).toEqual({ character_ids: ['peppa'] })
  })
})

describe('toggleCoverCharacterId', () => {
  it('新增与移除角色', () => {
    expect(toggleCoverCharacterId([], 'peppa')).toEqual(['peppa'])
    expect(toggleCoverCharacterId(['peppa'], 'george')).toEqual(['peppa', 'george'])
    expect(toggleCoverCharacterId(['peppa', 'george'], 'peppa')).toEqual(['george'])
  })

  it('默认最多 4 个', () => {
    expect(MAX_COVER_CHARACTERS).toBe(4)
    expect(toggleCoverCharacterId(['a', 'b', 'c', 'd'], 'e')).toEqual(['a', 'b', 'c', 'd'])
  })

  it('支持自定义上限', () => {
    expect(toggleCoverCharacterId(['a', 'b'], 'c', 2)).toEqual(['a', 'b'])
    expect(toggleCoverCharacterId(['a'], 'b', 2)).toEqual(['a', 'b'])
  })

  it('已在列表中的角色可以取消，即使已到达上限', () => {
    expect(toggleCoverCharacterId(['a', 'b', 'c', 'd'], 'b')).toEqual(['a', 'c', 'd'])
  })

  it('忽略空 id 与重复 id', () => {
    expect(toggleCoverCharacterId(['a'], '  ')).toEqual(['a'])
    expect(toggleCoverCharacterId(['a'], 'a')).toEqual([])
  })
})

describe('validateCoverCharacters', () => {
  it('至少要 1 个角色', () => {
    expect(MIN_COVER_CHARACTERS).toBe(1)
    expect(validateCoverCharacters([])).toContain('至少需要选择 1 个角色')
  })

  it('1 到 4 个角色通过', () => {
    expect(validateCoverCharacters(['a'])).toBe('')
    expect(validateCoverCharacters(['a', 'b', 'c', 'd'])).toBe('')
  })

  it('超过 4 个角色不通过', () => {
    expect(validateCoverCharacters(['a', 'b', 'c', 'd', 'e'])).toContain('最多选择 4 个角色')
  })
})
