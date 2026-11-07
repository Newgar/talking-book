import type { Character } from '../../shared/types'
import { AGE_OPTIONS, GENDER_OPTIONS, SPECIES_OPTIONS } from './characterProfile'

export interface CharacterDetailRow {
  label: string
  value: string
}

const ORIGIN_LABEL: Record<string, string> = {
  original: '原创角色',
  existing: '已有角色'
}

const EMPTY_VALUE = '未填写'
const UNKNOWN_VALUE = '不确定'

function trimValue(value?: string | null): string {
  return (value ?? '').trim()
}

function optionLabel(
  options: ReadonlyArray<{ readonly value: string; readonly label: string }>,
  value?: string | null
): string {
  const raw = trimValue(value)
  if (!raw) return ''
  return options.find((option) => option.value === raw)?.label ?? ''
}

function orEmpty(value?: string | null): string {
  return trimValue(value) || EMPTY_VALUE
}

/** 角色形象图：头像 → 第一张参考图 → 旧字段 ref_image。 */
export function characterImagePath(character: Character): string {
  const avatar = trimValue(character.avatar)
  if (avatar) return avatar
  const fromList = character.ref_images?.map(trimValue).find(Boolean)
  if (fromList) return fromList
  return trimValue(character.ref_image)
}

/** 音色文件：试音 → 参考音频。 */
export function characterVoicePath(character: Character): string {
  const preview = trimValue(character.voice_preview)
  if (preview) return preview
  return trimValue(character.voice_file)
}

export const STYLE_LABELS: Record<string, string> = {
  '3d': '3D',
  modern: '现代',
  flat: '平面',
  watercolor: '水彩',
  storybook: '手绘绘本',
  ink: '国风',
  comic: '卡通描边',
  clay: '黏土',
  oil: '油画'
}

/** 画风 id 转中文名：传入列表优先，其次内置映射，最后回退原始 id。 */
export function styleLabel(
  styleId?: string | null,
  styles?: readonly { id: string; name: string }[]
): string {
  const raw = trimValue(styleId)
  if (!raw) return EMPTY_VALUE
  const fromList = styles?.find((style) => style.id === raw)?.name
  const fromListName = trimValue(fromList)
  if (fromListName) return fromListName
  return STYLE_LABELS[raw] ?? raw
}

/** 把角色资料整理成详情弹窗的「标签 / 值」列表。 */
export function buildCharacterDetailRows(
  character: Character,
  styles?: readonly { id: string; name: string }[]
): CharacterDetailRow[] {
  const species = optionLabel(SPECIES_OPTIONS, character.species_type)
  const speciesName = trimValue(character.species_name)
  const speciesValue =
    species && character.species_type !== 'human' && speciesName
      ? `${species} · ${speciesName}`
      : species

  return [
    { label: '名字', value: trimValue(character.name_cn) || '未命名' },
    { label: '角色类型', value: speciesValue || EMPTY_VALUE },
    { label: '性别', value: optionLabel(GENDER_OPTIONS, character.gender) || UNKNOWN_VALUE },
    { label: '年龄段', value: optionLabel(AGE_OPTIONS, character.age_group) || UNKNOWN_VALUE },
    { label: '性格 / 特点', value: orEmpty(character.personality) },
    { label: '外形', value: orEmpty(character.appearance) },
    { label: '音色补充', value: orEmpty(character.voice_style) },
    { label: '来源', value: ORIGIN_LABEL[character.origin_type ?? ''] || EMPTY_VALUE },
    { label: '画风', value: styleLabel(character.art_style, styles) }
  ]
}
