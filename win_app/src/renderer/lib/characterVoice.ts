export const MAX_VOICE_BYTES = 10 * 1024 * 1024
export const VOICE_ACCEPT = 'audio/wav,audio/mpeg,.wav,.mp3'
const VOICE_EXTENSION = /\.(wav|mp3)$/i

/** 参考音频上传前校验；返回空串表示通过。 */
export function validateVoiceFile(
  file: Pick<File, 'name' | 'size' | 'type'>
): string {
  if (!VOICE_EXTENSION.test(file.name)) return '参考音频只支持 wav / mp3 格式'
  if (file.type && !file.type.startsWith('audio/')) {
    return '参考音频只支持 wav / mp3 格式'
  }
  if (file.size > MAX_VOICE_BYTES) return '参考音频不能超过 10MB'
  if (file.size <= 0) return '参考音频不能为空'
  return ''
}

/** 第 3 步必填：必须有音色和试音音频。 */
export function canSaveVoice(
  voiceKey?: string | null,
  previewPath?: string | null
): boolean {
  return Boolean((voiceKey || '').trim()) && Boolean((previewPath || '').trim())
}
