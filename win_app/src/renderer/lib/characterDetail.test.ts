import { describe, expect, it } from 'vitest'
import type { Character } from '../../shared/types'
import {
  buildCharacterDetailRows,
  characterImagePath,
  characterVoicePath,
  styleLabel
} from './characterDetail'

function makeCharacter(overrides: Partial<Character> = {}): Character {
  return {
    id: 'char-1',
    name_cn: '佩奇',
    name_en: 'Peppa',
    species_type: 'humanoid_animal',
    species_name: '猪',
    gender: 'female',
    age_group: 'child',
    personality: '活泼、爱跳泥坑',
    appearance: '穿红色连衣裙、粉色皮肤',
    voice_style: '音调偏高',
    origin_type: 'original',
    art_style: '3d',
    voice_file: 'voice/ref.wav',
    voice_id: 'voice-1',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides
  }
}

function rowValue(rows: ReturnType<typeof buildCharacterDetailRows>, label: string): string {
  return rows.find((row) => row.label === label)?.value ?? ''
}

describe('characterImagePath', () => {
  it('头像优先于参考图，旧字段兜底', () => {
    expect(
      characterImagePath(
        makeCharacter({
          avatar: 'avatar.png',
          ref_images: ['ref/reference.png'],
          ref_image: 'ref/old.png'
        })
      )
    ).toBe('avatar.png')
    expect(
      characterImagePath(
        makeCharacter({
          avatar: '   ',
          ref_images: ['  ref/reference.png  '],
          ref_image: 'ref/old.png'
        })
      )
    ).toBe('ref/reference.png')
    expect(
      characterImagePath(
        makeCharacter({ avatar: '', ref_images: [], ref_image: '  ref/old.png  ' })
      )
    ).toBe('ref/old.png')
  })

  it('跳过空字符串的参考图，全部为空返回空串', () => {
    expect(
      characterImagePath(
        makeCharacter({ avatar: '', ref_images: ['   ', ' ref/second.png '], ref_image: '' })
      )
    ).toBe('ref/second.png')
    expect(
      characterImagePath(makeCharacter({ avatar: '', ref_images: undefined, ref_image: undefined }))
    ).toBe('')
  })
})

describe('characterVoicePath', () => {
  it('试音优先于参考音频', () => {
    expect(
      characterVoicePath(
        makeCharacter({ voice_preview: ' voice/preview.wav ', voice_file: 'voice/ref.wav' })
      )
    ).toBe('voice/preview.wav')
    expect(characterVoicePath(makeCharacter({ voice_preview: '  ', voice_file: 'voice/ref.wav' })))
      .toBe('voice/ref.wav')
  })

  it('都为空的返回空串', () => {
    expect(characterVoicePath(makeCharacter({ voice_preview: '', voice_file: '' }))).toBe('')
    expect(
      characterVoicePath(makeCharacter({ voice_preview: undefined, voice_file: undefined }))
    ).toBe('')
  })
})

describe('buildCharacterDetailRows', () => {
  it('用中文标签映射角色资料', () => {
    const rows = buildCharacterDetailRows(makeCharacter())
    expect(rowValue(rows, '名字')).toBe('佩奇')
    expect(rows.some((row) => row.label === '英文名')).toBe(false)
    expect(rowValue(rows, '角色类型')).toBe('人形动物 · 猪')
    expect(rowValue(rows, '性别')).toBe('女性')
    expect(rowValue(rows, '年龄段')).toBe('儿童')
    expect(rowValue(rows, '性格 / 特点')).toBe('活泼、爱跳泥坑')
    expect(rowValue(rows, '外形')).toBe('穿红色连衣裙、粉色皮肤')
    expect(rowValue(rows, '音色补充')).toBe('音调偏高')
    expect(rowValue(rows, '来源')).toBe('原创角色')
    expect(rowValue(rows, '画风')).toBe('3D')
  })

  it('人类不拼接物种名，已有角色显示已有角色', () => {
    const rows = buildCharacterDetailRows(
      makeCharacter({ species_type: 'human', species_name: '猪', origin_type: 'existing' })
    )
    expect(rowValue(rows, '角色类型')).toBe('人类')
    expect(rowValue(rows, '来源')).toBe('已有角色')
  })

  it('空值给未填写，未知枚举给不确定且不抛异常', () => {
    const rows = buildCharacterDetailRows(
      makeCharacter({
        name_cn: '   ',
        name_en: '  ',
        species_type: 'unknown' as Character['species_type'],
        gender: '' as Character['gender'],
        age_group: 'weird' as Character['age_group'],
        personality: '',
        appearance: '   ',
        voice_style: undefined,
        origin_type: undefined,
        art_style: null
      })
    )
    expect(rowValue(rows, '名字')).toBe('未命名')
    expect(rows.some((row) => row.label === '英文名')).toBe(false)
    expect(rowValue(rows, '角色类型')).toBe('未填写')
    expect(rowValue(rows, '性别')).toBe('不确定')
    expect(rowValue(rows, '年龄段')).toBe('不确定')
    expect(rowValue(rows, '性格 / 特点')).toBe('未填写')
    expect(rowValue(rows, '外形')).toBe('未填写')
    expect(rowValue(rows, '音色补充')).toBe('未填写')
    expect(rowValue(rows, '来源')).toBe('未填写')
    expect(rowValue(rows, '画风')).toBe('未填写')
  })

  it('传入画风列表时优先用列表里的中文名', () => {
    const rows = buildCharacterDetailRows(makeCharacter({ art_style: 'watercolor' }), [
      { id: 'watercolor', name: '水彩风' }
    ])
    expect(rowValue(rows, '画风')).toBe('水彩风')
  })
})

describe('styleLabel', () => {
  it('内置画风 id 映射成中文名', () => {
    expect(styleLabel('3d')).toBe('3D')
    expect(styleLabel('watercolor')).toBe('水彩')
  })

  it('传入的画风列表优先于内置映射', () => {
    expect(styleLabel('watercolor', [{ id: 'watercolor', name: '水彩风' }])).toBe('水彩风')
  })

  it('空 id 给未填写，未知 id 回退原始值', () => {
    expect(styleLabel('')).toBe('未填写')
    expect(styleLabel(null)).toBe('未填写')
    expect(styleLabel(undefined)).toBe('未填写')
    expect(styleLabel('unknown-style')).toBe('unknown-style')
  })
})
