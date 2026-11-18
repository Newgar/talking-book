import { describe, expect, it } from 'vitest'
import {
  RECORDING_MAX_SECONDS,
  RECORDING_MIN_SECONDS,
  RECORDING_SCRIPT,
  encodeWav,
  formatDuration
} from './recording'

function ascii(bytes: Uint8Array, offset: number, length: number): string {
  return String.fromCharCode(...Array.from(bytes.slice(offset, offset + length)))
}

function readBlob(blob: Blob): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(blob)
  })
}

async function readWav(samples: Float32Array, sampleRate: number) {
  const blob = encodeWav(samples, sampleRate)
  const bytes = new Uint8Array(await readBlob(blob))
  return { blob, bytes, view: new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength) }
}

describe('录音常量', () => {
  it('最长 60 秒、最短 2 秒', () => {
    expect(RECORDING_MAX_SECONDS).toBe(60)
    expect(RECORDING_MIN_SECONDS).toBe(2)
  })

  it('朗读文本长度为 80–200 个汉字', () => {
    const count = (RECORDING_SCRIPT.match(/[\u4e00-\u9fa5]/g) || []).length
    expect(count).toBeGreaterThanOrEqual(80)
    expect(count).toBeLessThanOrEqual(200)
  })
})

describe('formatDuration', () => {
  it('0 秒格式化为 00:00', () => {
    expect(formatDuration(0)).toBe('00:00')
  })

  it('65 秒格式化为 01:05', () => {
    expect(formatDuration(65)).toBe('01:05')
  })

  it('不足 1 秒向下取整', () => {
    expect(formatDuration(0.9)).toBe('00:00')
    expect(formatDuration(59.9)).toBe('00:59')
  })

  it('异常值按 0 处理', () => {
    expect(formatDuration(Number.NaN)).toBe('00:00')
    expect(formatDuration(-3)).toBe('00:00')
  })
})

describe('encodeWav', () => {
  it('生成合法的 RIFF/WAVE 头', async () => {
    const samples = new Float32Array([0, 0.25, -0.25, 1])
    const { bytes, view, blob } = await readWav(samples, 48000)

    expect(blob.type).toBe('audio/wav')
    expect(bytes.byteLength).toBe(44 + samples.length * 2)
    expect(ascii(bytes, 0, 4)).toBe('RIFF')
    expect(view.getUint32(4, true)).toBe(bytes.byteLength - 8)
    expect(ascii(bytes, 8, 4)).toBe('WAVE')
    expect(ascii(bytes, 12, 4)).toBe('fmt ')
    expect(view.getUint32(16, true)).toBe(16)
    expect(view.getUint16(20, true)).toBe(1)
    expect(view.getUint16(22, true)).toBe(1)
    expect(view.getUint32(24, true)).toBe(48000)
    expect(view.getUint32(28, true)).toBe(96000)
    expect(view.getUint16(32, true)).toBe(2)
    expect(view.getUint16(34, true)).toBe(16)
    expect(ascii(bytes, 36, 4)).toBe('data')
    expect(view.getUint32(40, true)).toBe(samples.length * 2)
  })

  it('采样率保留输入值', async () => {
    const { view } = await readWav(new Float32Array([0]), 16000)
    expect(view.getUint32(24, true)).toBe(16000)
    expect(view.getUint32(28, true)).toBe(32000)
  })

  it('采样值 clamp 到 -1..1 并写成 16-bit 小端', async () => {
    const samples = new Float32Array([-2, 2, 0, 0.5, -0.5])
    const { view } = await readWav(samples, 44100)

    expect(view.getInt16(44, true)).toBe(-32768)
    expect(view.getInt16(46, true)).toBe(32767)
    expect(view.getInt16(48, true)).toBe(0)
    expect(view.getInt16(50, true)).toBe(16384)
    expect(view.getInt16(52, true)).toBe(-16384)
  })

  it('空采样只生成 44 字节头', async () => {
    const { bytes, view } = await readWav(new Float32Array(0), 44100)
    expect(bytes.byteLength).toBe(44)
    expect(view.getUint32(40, true)).toBe(0)
  })
})
