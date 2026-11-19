import { describe, expect, it } from 'vitest'
import type { ModelSettings } from '../../shared/types'
import {
  buildModelSettingsPatch,
  toModelDraft,
  validateModelDraft
} from './modelSettings'

const SAVED: ModelSettings = {
  chat: { base_url: 'https://api.example.com/v1', model: 'qwen-plus', timeout: 120, has_key: true },
  image: {
    base_url: 'https://api.example.com/v1',
    model: 'wanx-v1',
    size: '1024x1024',
    timeout: 180,
    has_key: true
  },
  tts: {
    provider: 'bailian',
    base_url: 'https://dashscope.aliyuncs.com',
    model: 'cosyvoice-v1',
    voice: 'longxiaochun',
    has_key: false
  },
  concurrency: 4
}

describe('toModelDraft', () => {
  it('把已保存配置转成可编辑草稿，api_key 永远留空', () => {
    const draft = toModelDraft(SAVED)
    expect(draft.chat).toEqual({
      base_url: 'https://api.example.com/v1',
      model: 'qwen-plus',
      timeout: 120,
      api_key: ''
    })
    expect(draft.tts.voice).toBe('longxiaochun')
    expect(draft.concurrency).toBe(4)
  })
})

describe('buildModelSettingsPatch', () => {
  it('没有改动时提交空对象', () => {
    const draft = toModelDraft(SAVED)
    expect(buildModelSettingsPatch(SAVED, draft)).toEqual({})
  })

  it('只提交改动过的字段', () => {
    const draft = toModelDraft(SAVED)
    draft.chat.model = 'qwen-max'
    expect(buildModelSettingsPatch(SAVED, draft)).toEqual({
      chat: { model: 'qwen-max' }
    })
  })

  it('空的 api_key 不提交，已保存的密钥保持不变', () => {
    const draft = toModelDraft(SAVED)
    draft.chat.api_key = '   '
    draft.image.api_key = ''
    draft.tts.api_key = ''
    expect(buildModelSettingsPatch(SAVED, draft)).toEqual({})
  })

  it('填写 api_key 时只提交该组的 key 与其它改动', () => {
    const draft = toModelDraft(SAVED)
    draft.image.api_key = ' sk-image-123 '
    draft.image.size = '768x768'
    expect(buildModelSettingsPatch(SAVED, draft)).toEqual({
      image: { size: '768x768', api_key: 'sk-image-123' }
    })
  })

  it('去掉首尾空格，并发数单独提交', () => {
    const draft = toModelDraft(SAVED)
    draft.tts.voice = ' longwan '
    draft.concurrency = 6
    expect(buildModelSettingsPatch(SAVED, draft)).toEqual({
      tts: { voice: 'longwan' },
      concurrency: 6
    })
  })
})

describe('validateModelDraft', () => {
  it('合法配置不报错', () => {
    expect(validateModelDraft(toModelDraft(SAVED))).toBe('')
  })

  it('并发数必须在 1–16 之间', () => {
    const draft = toModelDraft(SAVED)
    draft.concurrency = 0
    expect(validateModelDraft(draft)).toContain('并发数')
    draft.concurrency = 17
    expect(validateModelDraft(draft)).toContain('并发数')
  })

  it('超时必须为正整数且不超过 600 秒', () => {
    const draft = toModelDraft(SAVED)
    draft.chat.timeout = 0
    expect(validateModelDraft(draft)).toContain('文本模型超时')
    draft.chat.timeout = 601
    expect(validateModelDraft(draft)).toContain('文本模型超时')
    draft.chat.timeout = 120.5
    expect(validateModelDraft(draft)).toContain('文本模型超时')
  })
})
