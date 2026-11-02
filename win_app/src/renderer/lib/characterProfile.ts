export const MAX_REF_BYTES = 10 * 1024 * 1024
export const REF_ACCEPT = 'image/png,image/jpeg,image/webp'
const REF_EXTENSION = /\.(png|jpe?g|webp)$/i

/** 角色弹窗第一步：中文名与性格/特点都必填，不收集英文名。 */
export function validateCharacterProfile(nameCn: string, traits: string): string {
  if (!nameCn.trim()) return '请填写角色名字'
  if (!traits.trim()) return '请填写角色性格或特点'
  return ''
}

/** 上传前先在前端校验格式与体积，避免把超限文件发给本地服务。 */
export function validateReferenceFile(file: Pick<File, 'name' | 'size' | 'type'>): string {
  if (!REF_EXTENSION.test(file.name)) return '参考图只支持 png / jpg / webp 格式'
  if (file.type && !file.type.startsWith('image/')) return '参考图只支持 png / jpg / webp 格式'
  if (file.size > MAX_REF_BYTES) return '参考图不能超过 10MB'
  if (file.size <= 0) return '参考图不能为空'
  return ''
}

/**
 * 新建角色时没有英文名，本地 id 用时间戳 + 随机串生成，
 * 满足后端 `^[a-z0-9][a-z0-9-]*$`，不会因中文名 slugify 成空而冲突。
 */
export function createCharacterId(now = Date.now(), random = Math.random()): string {
  const stamp = now.toString(36)
  const suffix = Math.floor(random * 36 ** 4)
    .toString(36)
    .padStart(4, '0')
  return `char-${stamp}-${suffix}`
}
