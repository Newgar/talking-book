import { describe, expect, it } from 'vitest'
import { MAX_VOICE_BYTES, canSaveVoice, validateVoiceFile } from './characterVoice'

describe('角色音色校验', () => {
  it('参考音频只接受 wav / mp3 且不超过 10MB', () => {
    expect(validateVoiceFile({ name: 'ref.wav', size: 1024, type: 'audio/wav' })).toBe('')
    expect(validateVoiceFile({ name: 'ref.mp3', size: 1024, type: 'audio/mpeg' })).toBe('')
    expect(validateVoiceFile({ name: 'ref.m4a', size: 1024, type: 'audio/mp4' })).toContain(
      'wav / mp3'
    )
    expect(
      validateVoiceFile({ name: 'big.wav', size: MAX_VOICE_BYTES + 1, type: 'audio/wav' })
    ).toBe('参考音频不能超过 10MB')
    expect(validateVoiceFile({ name: 'empty.wav', size: 0, type: 'audio/wav' })).toBe(
      '参考音频不能为空'
    )
  })

  it('音色与试音音频都就绪才能保存', () => {
    expect(canSaveVoice('', '')).toBe(false)
    expect(canSaveVoice('bv_1', '')).toBe(false)
    expect(canSaveVoice('', 'characters/_drafts/voice/a.wav')).toBe(false)
    expect(canSaveVoice('bv_1', 'characters/_drafts/voice/a.wav')).toBe(true)
  })
})
