import type { AccountUsageItem } from '../../shared/types'

/** 用量类型筛选项，与服务端 `type` 字段保持一致。 */
export const USAGE_TYPE_OPTIONS = [
  { value: 'text', label: '文本生成' },
  { value: 'image', label: '图片生成' },
  { value: 'audio', label: '音频生成' },
  { value: 'voice', label: '音色生成' }
] as const

/**
 * 取用量类型：优先服务端返回的 `type`；
 * 老数据没有 `type` 时按 `modality` / `model` 推导。
 */
export function usageTypeOf(item: AccountUsageItem): string {
  const declared = (item.type || '').trim().toLowerCase()
  if (declared) return declared

  const modality = (item.modality || '').trim().toLowerCase()
  const model = (item.model || '').trim().toLowerCase()

  if (modality === 'image' || modality === 'images') return 'image'
  if (modality === 'tts') {
    return model.startsWith('voice-enrollment') ? 'voice' : 'audio'
  }
  return 'text'
}

/** 取用量类型文案：优先 `type_label`，否则按类型映射，未知类型返回「未知」。 */
export function usageTypeLabel(item: AccountUsageItem): string {
  const declared = (item.type_label || '').trim()
  if (declared) return declared

  const type = usageTypeOf(item)
  const option = USAGE_TYPE_OPTIONS.find((entry) => entry.value === type)
  return option?.label ?? '未知'
}
