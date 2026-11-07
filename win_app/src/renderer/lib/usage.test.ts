import { describe, expect, it } from 'vitest'
import type { AccountUsageItem } from '../../shared/types'
import { USAGE_TYPE_OPTIONS, usageTypeLabel, usageTypeOf } from './usage'

function item(patch: Partial<AccountUsageItem>): AccountUsageItem {
  return { points: 1, ...patch }
}

describe('用量类型推导', () => {
  it('优先使用服务端返回的 type', () => {
    expect(usageTypeOf(item({ type: 'image', modality: 'tts', model: 'anything' }))).toBe('image')
    expect(usageTypeOf(item({ type: 'voice', modality: 'image' }))).toBe('voice')
  })

  it('没有 type 时从 modality 推导图片生成', () => {
    expect(usageTypeOf(item({ modality: 'image' }))).toBe('image')
    expect(usageTypeOf(item({ modality: 'images' }))).toBe('image')
  })

  it('tts 且模型为 voice-enrollment 开头时推导为音色生成', () => {
    expect(usageTypeOf(item({ modality: 'tts', model: 'voice-enrollment-v2' }))).toBe('voice')
  })

  it('其余 tts 推导为音频生成', () => {
    expect(usageTypeOf(item({ modality: 'tts', model: 'speech-1' }))).toBe('audio')
  })

  it('其他模态或完全没有信息时兜底为文本生成', () => {
    expect(usageTypeOf(item({ modality: 'outline' }))).toBe('text')
    expect(usageTypeOf(item({ modality: 'chat' }))).toBe('text')
    expect(usageTypeOf(item({}))).toBe('text')
  })
})

describe('用量类型文案', () => {
  it('选项表覆盖四类用量', () => {
    expect(USAGE_TYPE_OPTIONS.map((option) => option.value)).toEqual([
      'text',
      'image',
      'audio',
      'voice'
    ])
    expect(USAGE_TYPE_OPTIONS.map((option) => option.label)).toEqual([
      '文本生成',
      '图片生成',
      '音频生成',
      '音色生成'
    ])
  })

  it('优先使用服务端返回的 type_label', () => {
    expect(usageTypeLabel(item({ type: 'text', type_label: '自定义文案' }))).toBe('自定义文案')
  })

  it('没有 type_label 时按推导出的类型映射中文', () => {
    expect(usageTypeLabel(item({ type: 'image' }))).toBe('图片生成')
    expect(usageTypeLabel(item({ type: 'audio' }))).toBe('音频生成')
    expect(usageTypeLabel(item({ type: 'voice' }))).toBe('音色生成')
    expect(usageTypeLabel(item({ type: 'text' }))).toBe('文本生成')
    expect(usageTypeLabel(item({ modality: 'tts', model: 'speech-1' }))).toBe('音频生成')
  })

  it('类型无法识别且没有文案时兜底为未知', () => {
    expect(usageTypeLabel(item({ type: 'unknown-type' }))).toBe('未知')
    expect(usageTypeLabel(item({ type: 'other', type_label: '  ' }))).toBe('未知')
  })
})
