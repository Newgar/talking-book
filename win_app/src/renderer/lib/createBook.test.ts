import { describe, expect, it } from 'vitest'
import type { ArtStyle, BookCharacter } from '../../shared/types'
import {
  THEME_MAX_LENGTH,
  THEME_MIN_LENGTH,
  buildCoverUpdatePayload,
  buildOutlinePayload,
  buildProjectPayload,
  validateTheme
} from './createBook'

const ART_STYLE: ArtStyle = {
  id: '3d',
  name: '3D',
  prompt: '3D cartoon character, soft shading, clean render'
}

const CHARACTERS: BookCharacter[] = [
  { id: 'peppa', name_cn: '佩奇', name_en: 'Peppa' },
  { id: 'george', name_cn: '乔治', name_en: 'George' }
]

describe('故事主题长度校验', () => {
  it('19 字不通过', () => {
    expect(THEME_MIN_LENGTH).toBe(20)
    expect(validateTheme('一'.repeat(19))).toContain('至少 20 个字')
  })

  it('20 字通过', () => {
    expect(validateTheme('一'.repeat(20))).toBe('')
  })

  it('500 字通过', () => {
    expect(THEME_MAX_LENGTH).toBe(500)
    expect(validateTheme('一'.repeat(500))).toBe('')
  })

  it('501 字不通过', () => {
    expect(validateTheme('一'.repeat(501))).toContain('最多 500 个字')
  })

  it('空主题不通过', () => {
    expect(validateTheme('   ')).toBe('请填写故事主题')
  })
})

describe('创建绘本 payload', () => {
  it('不包含标题，只带主题与生成参数', () => {
    const payload = buildProjectPayload({
      theme: '佩奇和家人去动物园认识大象和长颈鹿',
      pageCount: 12,
      templateId: 'peppa-zoo',
      templateVersion: 2,
      styleId: 'default',
      artStyle: ART_STYLE,
      characters: CHARACTERS
    })

    expect('title_cn' in payload).toBe(false)
    expect('title_en' in payload).toBe(false)
    expect(payload).toEqual({
      theme: '佩奇和家人去动物园认识大象和长颈鹿',
      page_count: 12,
      template_id: 'peppa-zoo',
      template_version: 2,
      style_id: 'default',
      art_style: ART_STYLE,
      characters: CHARACTERS
    })
  })

  it('去掉主题首尾空白', () => {
    const payload = buildProjectPayload({
      theme: '  佩奇和家人去动物园认识大象和长颈鹿  ',
      pageCount: 8,
      templateId: 'peppa-zoo',
      templateVersion: 1,
      styleId: 'default',
      artStyle: ART_STYLE,
      characters: CHARACTERS
    })

    expect(payload.theme).toBe('佩奇和家人去动物园认识大象和长颈鹿')
  })
})

describe('大纲 payload', () => {
  it('带上主题、页数与角色', () => {
    const payload = buildOutlinePayload({
      theme: '佩奇和家人去动物园认识大象和长颈鹿',
      pageCount: 8,
      characterIds: ['peppa', 'george']
    })

    expect(payload).toEqual({
      theme: '佩奇和家人去动物园认识大象和长颈鹿',
      page_count: 8,
      character_ids: ['peppa', 'george']
    })
  })
})

describe('封面更新 payload', () => {
  const original = {
    titleCn: '动物园的一天',
    titleEn: 'A Day at the Zoo',
    visualDescription: '佩奇和乔治站在动物园门口'
  }

  it('没有修改时返回 null', () => {
    expect(
      buildCoverUpdatePayload(original, {
        titleCn: '动物园的一天',
        titleEn: 'A Day at the Zoo',
        visualDescription: '佩奇和乔治站在动物园门口'
      })
    ).toBeNull()
  })

  it('只提交改动过的字段', () => {
    expect(
      buildCoverUpdatePayload(original, {
        titleCn: '  动物园的早晨  ',
        titleEn: 'A Day at the Zoo',
        visualDescription: '佩奇和乔治站在动物园门口'
      })
    ).toEqual({ title_cn: '动物园的早晨' })

    expect(
      buildCoverUpdatePayload(original, {
        titleCn: '动物园的一天',
        titleEn: 'A Day at the Zoo',
        visualDescription: '佩奇和乔治在动物园看大象'
      })
    ).toEqual({ visual_description: '佩奇和乔治在动物园看大象' })
  })
})
