import type { ModelSettings, ModelSettingsUpdate } from '../../shared/types'

/** 模型配置页的可编辑草稿：api_key 永远不回填，空字符串表示不修改。 */
export interface ModelDraft {
  chat: { base_url: string; model: string; timeout: number; api_key: string }
  image: {
    base_url: string
    model: string
    size: string
    timeout: number
    api_key: string
  }
  tts: {
    provider: string
    base_url: string
    model: string
    voice: string
    api_key: string
  }
  concurrency: number
}

export const TIMEOUT_MIN = 1
export const TIMEOUT_MAX = 600
export const CONCURRENCY_MIN = 1
export const CONCURRENCY_MAX = 16

export function toModelDraft(settings: ModelSettings): ModelDraft {
  return {
    chat: {
      base_url: settings.chat.base_url,
      model: settings.chat.model,
      timeout: settings.chat.timeout,
      api_key: ''
    },
    image: {
      base_url: settings.image.base_url,
      model: settings.image.model,
      size: settings.image.size,
      timeout: settings.image.timeout,
      api_key: ''
    },
    tts: {
      provider: settings.tts.provider,
      base_url: settings.tts.base_url,
      model: settings.tts.model,
      voice: settings.tts.voice,
      api_key: ''
    },
    concurrency: settings.concurrency
  }
}

function changed<T>(next: T, initial: T): boolean {
  return next !== initial
}

/**
 * 只提交改动过的字段：
 * - 文本/URL 去首尾空格后再比较；
 * - api_key 无法回显，非空才提交，空字符串表示保留原密钥。
 */
export function buildModelSettingsPatch(
  initial: ModelSettings,
  draft: ModelDraft
): ModelSettingsUpdate {
  const patch: ModelSettingsUpdate = {}

  const chat: NonNullable<ModelSettingsUpdate['chat']> = {}
  if (changed(draft.chat.base_url.trim(), initial.chat.base_url.trim())) {
    chat.base_url = draft.chat.base_url.trim()
  }
  if (changed(draft.chat.model.trim(), initial.chat.model.trim())) {
    chat.model = draft.chat.model.trim()
  }
  if (changed(draft.chat.timeout, initial.chat.timeout)) chat.timeout = draft.chat.timeout
  if (draft.chat.api_key.trim()) chat.api_key = draft.chat.api_key.trim()
  if (Object.keys(chat).length > 0) patch.chat = chat

  const image: NonNullable<ModelSettingsUpdate['image']> = {}
  if (changed(draft.image.base_url.trim(), initial.image.base_url.trim())) {
    image.base_url = draft.image.base_url.trim()
  }
  if (changed(draft.image.model.trim(), initial.image.model.trim())) {
    image.model = draft.image.model.trim()
  }
  if (changed(draft.image.size.trim(), initial.image.size.trim())) {
    image.size = draft.image.size.trim()
  }
  if (changed(draft.image.timeout, initial.image.timeout)) image.timeout = draft.image.timeout
  if (draft.image.api_key.trim()) image.api_key = draft.image.api_key.trim()
  if (Object.keys(image).length > 0) patch.image = image

  const tts: NonNullable<ModelSettingsUpdate['tts']> = {}
  if (changed(draft.tts.provider.trim(), initial.tts.provider.trim())) {
    tts.provider = draft.tts.provider.trim()
  }
  if (changed(draft.tts.base_url.trim(), initial.tts.base_url.trim())) {
    tts.base_url = draft.tts.base_url.trim()
  }
  if (changed(draft.tts.model.trim(), initial.tts.model.trim())) {
    tts.model = draft.tts.model.trim()
  }
  if (changed(draft.tts.voice.trim(), initial.tts.voice.trim())) {
    tts.voice = draft.tts.voice.trim()
  }
  if (draft.tts.api_key.trim()) tts.api_key = draft.tts.api_key.trim()
  if (Object.keys(tts).length > 0) patch.tts = tts

  if (changed(draft.concurrency, initial.concurrency)) {
    patch.concurrency = draft.concurrency
  }

  return patch
}

function timeoutError(label: string, value: number): string {
  if (Number.isInteger(value) && value >= TIMEOUT_MIN && value <= TIMEOUT_MAX) return ''
  return `${label}超时必须是 ${TIMEOUT_MIN}–${TIMEOUT_MAX} 的整数（秒）`
}

/** 保存前校验数值边界，返回中文错误；空字符串表示通过。 */
export function validateModelDraft(draft: ModelDraft): string {
  const chat = timeoutError('文本模型', draft.chat.timeout)
  if (chat) return chat
  const image = timeoutError('图片模型', draft.image.timeout)
  if (image) return image
  if (
    !Number.isInteger(draft.concurrency) ||
    draft.concurrency < CONCURRENCY_MIN ||
    draft.concurrency > CONCURRENCY_MAX
  ) {
    return `并发数必须是 ${CONCURRENCY_MIN}–${CONCURRENCY_MAX} 的整数`
  }
  return ''
}
