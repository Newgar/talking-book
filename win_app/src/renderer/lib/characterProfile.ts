import type { CharacterOrigin } from '../../shared/types'

export const MAX_REF_BYTES = 10 * 1024 * 1024
export const REF_ACCEPT = 'image/png,image/jpeg,image/webp'
const REF_EXTENSION = /\.(png|jpe?g|webp)$/i

export const SPECIES_OPTIONS = [
  { value: 'humanoid_animal', label: '人形动物' },
  { value: 'human', label: '人类' },
  { value: 'animal', label: '动物' },
  { value: 'fantasy', label: '奇幻角色' },
  { value: 'other', label: '其他' }
] as const

export const GENDER_OPTIONS = [
  { value: 'female', label: '女性' },
  { value: 'male', label: '男性' },
  { value: 'neutral', label: '中性' },
  { value: 'unspecified', label: '不确定' }
] as const

export const AGE_OPTIONS = [
  { value: 'child', label: '儿童' },
  { value: 'teen', label: '青少年' },
  { value: 'young_adult', label: '青年' },
  { value: 'middle_aged', label: '中年' },
  { value: 'elderly', label: '老年' },
  { value: 'unspecified', label: '不确定' }
] as const

export interface CharacterProfileInput {
  nameCn: string
  speciesType: string
  speciesName: string
  gender: string
  ageGroup: string
  personality: string
  appearance: string
  voiceStyle: string
}

/** 角色资料必填校验；返回空串表示通过。 */
export function validateCharacterProfile(profile: CharacterProfileInput): string {
  if (!profile.nameCn.trim()) return '请填写角色名字'
  if (!profile.speciesType) return '请选择角色类型'
  if (profile.speciesType !== 'human' && !profile.speciesName.trim()) {
    return '请填写具体物种'
  }
  if (!profile.gender) return '请选择性别'
  if (!profile.ageGroup) return '请选择年龄段'
  if (!profile.personality.trim()) return '请填写角色性格或特点'
  if (!profile.appearance.trim()) return '请填写角色外形描述'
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

/** 第 2 步：已有角色直接使用上传图；原创角色需要生图。 */
export function characterImageMode(origin: CharacterOrigin): 'upload' | 'generate' {
  return origin === 'existing' ? 'upload' : 'generate'
}
