import { describe, expect, it } from 'vitest'
import type { BookPage } from '../../shared/types'
import {
  MAX_PAGE_CHARACTERS,
  pageDraftToPayload,
  toPageDraft,
  toggleCharacterId
} from './pageDraft'

function makePage(overrides: Partial<BookPage> = {}): BookPage {
  return {
    number: 1,
    character_ids: ['peppa'],
    word_cn: '大象',
    word_en: 'Elephant',
    visual_description: '佩奇在动物园看大象',
    image_prompt: 'peppa at the zoo, elephant',
    transcript_cn: '这是大象',
    image: 'images/1.png',
    audio: 'audio/1.mp3',
    status: { script: 'done', image: 'done', audio: 'done' },
    ...overrides
  }
}

describe('toPageDraft', () => {
  it('按 v3 字段生成草稿', () => {
    expect(toPageDraft(makePage({ character_ids: ['peppa', 'george'] }))).toEqual({
      characterIds: ['peppa', 'george'],
      wordCn: '大象',
      wordEn: 'Elephant',
      transcriptCn: '这是大象',
      visualDescription: '佩奇在动物园看大象'
    })
  })

  it('角色数量为 4 个时全部保留', () => {
    const draft = toPageDraft(makePage({ character_ids: ['a', 'b', 'c', 'd'] }))
    expect(draft.characterIds).toEqual(['a', 'b', 'c', 'd'])
  })

  it('角色数量超过 4 个时只保留前 4 个', () => {
    const draft = toPageDraft(makePage({ character_ids: ['a', 'b', 'c', 'd', 'e'] }))
    expect(draft.characterIds).toEqual(['a', 'b', 'c', 'd'])
  })

  it('兼容缺少 v3 字段的旧页面数据', () => {
    const legacy = {
      ...makePage(),
      character_ids: undefined,
      word_cn: undefined,
      word_en: undefined,
      transcript_cn: undefined,
      visual_description: undefined
    } as unknown as BookPage

    expect(toPageDraft(legacy)).toEqual({
      characterIds: [],
      wordCn: '',
      wordEn: '',
      transcriptCn: '',
      visualDescription: ''
    })
  })
})

describe('pageDraftToPayload', () => {
  it('只提交 v3 字段并去掉首尾空格', () => {
    const payload = pageDraftToPayload({
      characterIds: ['peppa', 'george'],
      wordCn: '  大象 ',
      wordEn: ' Elephant ',
      transcriptCn: ' 这是大象 ',
      visualDescription: ' 佩奇在动物园看大象 '
    })

    expect(payload).toEqual({
      character_ids: ['peppa', 'george'],
      word_cn: '大象',
      word_en: 'Elephant',
      transcript_cn: '这是大象',
      visual_description: '佩奇在动物园看大象'
    })
    expect(payload).not.toHaveProperty('character_id')
    expect(payload).not.toHaveProperty('animal_cn')
    expect(payload).not.toHaveProperty('animal_en')
    expect(payload).not.toHaveProperty('transcript_en')
  })

  it('提交前把角色截断到 4 个', () => {
    const payload = pageDraftToPayload({
      characterIds: ['a', 'b', 'c', 'd', 'e'],
      wordCn: '单词',
      wordEn: 'Word',
      transcriptCn: '台词',
      visualDescription: '描述'
    })
    expect(payload.character_ids).toEqual(['a', 'b', 'c', 'd'])
  })
})

describe('toggleCharacterId', () => {
  it('新增与移除角色', () => {
    expect(toggleCharacterId([], 'peppa')).toEqual(['peppa'])
    expect(toggleCharacterId(['peppa'], 'george')).toEqual(['peppa', 'george'])
    expect(toggleCharacterId(['peppa', 'george'], 'peppa')).toEqual(['george'])
  })

  it('最多 4 个（默认上限）', () => {
    const ids = ['a', 'b', 'c', 'd']
    expect(toggleCharacterId(ids, 'e')).toEqual(['a', 'b', 'c', 'd'])
    expect(MAX_PAGE_CHARACTERS).toBe(4)
  })

  it('支持自定义上限', () => {
    expect(toggleCharacterId(['a', 'b'], 'c', 2)).toEqual(['a', 'b'])
    expect(toggleCharacterId(['a'], 'b', 2)).toEqual(['a', 'b'])
  })

  it('已在列表中的角色可以取消，即使已到达上限', () => {
    expect(toggleCharacterId(['a', 'b', 'c', 'd'], 'b')).toEqual(['a', 'c', 'd'])
  })

  it('忽略空 id 与重复 id', () => {
    expect(toggleCharacterId(['a'], '  ')).toEqual(['a'])
    expect(toggleCharacterId(['a'], 'a')).toEqual([])
  })
})
