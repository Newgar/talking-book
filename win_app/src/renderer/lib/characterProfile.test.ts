import { describe, expect, it } from 'vitest'
import {
  MAX_REF_BYTES,
  createCharacterId,
  validateCharacterProfile,
  validateReferenceFile
} from './characterProfile'

describe('角色弹窗第一步校验', () => {
  it('名字与性格/特点都必填', () => {
    expect(validateCharacterProfile('', '活泼')).toBe('请填写角色名字')
    expect(validateCharacterProfile('佩奇', '   ')).toBe('请填写角色性格或特点')
    expect(validateCharacterProfile('佩奇', '活泼、爱跳泥坑')).toBe('')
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
