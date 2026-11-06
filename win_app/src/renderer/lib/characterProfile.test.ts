import { describe, expect, it } from 'vitest'
import {
  MAX_REF_BYTES,
  characterImageMode,
  createCharacterId,
  validateCharacterProfile,
  validateReferenceFile
} from './characterProfile'

const PROFILE = {
  nameCn: '佩奇',
  speciesType: 'humanoid_animal',
  speciesName: '猪',
  gender: 'female',
  ageGroup: 'child',
  personality: '活泼、爱跳',
  appearance: '穿红色连衣裙',
  voiceStyle: ''
}

describe('角色弹窗第一步校验', () => {
  it('名字、类型、性别、年龄、性格、外形都必填', () => {
    expect(validateCharacterProfile({ ...PROFILE, nameCn: '' })).toBe('请填写角色名字')
    expect(validateCharacterProfile({ ...PROFILE, speciesType: '' })).toBe('请选择角色类型')
    expect(validateCharacterProfile({ ...PROFILE, speciesName: '' })).toBe('请填写具体物种')
    expect(validateCharacterProfile({ ...PROFILE, gender: '' })).toBe('请选择性别')
    expect(validateCharacterProfile({ ...PROFILE, ageGroup: '' })).toBe('请选择年龄段')
    expect(validateCharacterProfile({ ...PROFILE, personality: '  ' })).toBe(
      '请填写角色性格或特点'
    )
    expect(validateCharacterProfile({ ...PROFILE, appearance: '' })).toBe('请填写角色外形描述')
    expect(validateCharacterProfile(PROFILE)).toBe('')
  })

  it('人类不要求填写具体物种', () => {
    expect(
      validateCharacterProfile({ ...PROFILE, speciesType: 'human', speciesName: '' })
    ).toBe('')
  })

  it('参考图只接受 png / jpg / webp 且不超过 10MB', () => {
    expect(validateReferenceFile({ name: 'ref.png', size: 1024, type: 'image/png' })).toBe('')
    expect(validateReferenceFile({ name: 'ref.gif', size: 1024, type: 'image/gif' })).toContain(
      'png / jpg / webp'
    )
    expect(
      validateReferenceFile({ name: 'big.jpg', size: MAX_REF_BYTES + 1, type: 'image/jpeg' })
    ).toBe('参考图不能超过 10MB')
  })

  it('自动生成的角色 id 符合后端 slug 规则', () => {
    const id = createCharacterId(1700000000000, 0.1234)
    expect(id).toMatch(/^[a-z0-9][a-z0-9-]*$/)
    expect(id.length).toBeLessThanOrEqual(64)
  })
})

describe('角色第 2 步图片来源', () => {
  it('已有角色直接使用上传图，不需要生图', () => {
    expect(characterImageMode('existing')).toBe('upload')
  })

  it('原创角色需要生图', () => {
    expect(characterImageMode('original')).toBe('generate')
  })
})
