export const RECORDING_MAX_SECONDS = 60
export const RECORDING_MIN_SECONDS = 2

/** 弹窗里展示的朗读文本（约 30 秒，含情绪和停顿）。 */
export const RECORDING_SCRIPT = `春天来了，森林里的小动物们一起去郊游。
小兔子背着小书包，小熊抱着蜂蜜罐，小鸟在树枝上唱歌。
“前面有一条小河，我们怎么过去呢？”小兔子问。
小熊想了想，说：“别担心，我们一起搭一座小桥吧！”
大家找来了树枝和石头，很快搭好了桥。
过了河，他们坐在草地上分享点心，笑声传得很远很远。`

/** 是否支持录音（浏览器 API 与安全上下文）。 */
export function canUseRecorder(): boolean {
  if (typeof window === 'undefined') return false
  if (typeof navigator === 'undefined') return false
  const mediaDevices = navigator.mediaDevices
  if (!mediaDevices || typeof mediaDevices.getUserMedia !== 'function') return false
  if (typeof window.isSecureContext === 'boolean' && !window.isSecureContext) return false
  return typeof MediaRecorder !== 'undefined'
}

/** 秒数格式化为 mm:ss。 */
export function formatDuration(seconds: number): string {
  const safe = Number.isFinite(seconds) && seconds > 0 ? seconds : 0
  const total = Math.floor(safe)
  const minutes = String(Math.floor(total / 60)).padStart(2, '0')
  const rest = String(total % 60).padStart(2, '0')
  return `${minutes}:${rest}`
}

function writeAscii(view: DataView, offset: number, text: string): void {
  for (let i = 0; i < text.length; i += 1) {
    view.setUint8(offset + i, text.charCodeAt(i))
  }
}

/** 把 Float32 单声道 PCM 编码为 16-bit WAV Blob。sampleRate 保留输入值。 */
export function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const dataBytes = samples.length * 2
  const buffer = new ArrayBuffer(44 + dataBytes)
  const view = new DataView(buffer)

  writeAscii(view, 0, 'RIFF')
  view.setUint32(4, 36 + dataBytes, true)
  writeAscii(view, 8, 'WAVE')

  writeAscii(view, 12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)

  writeAscii(view, 36, 'data')
  view.setUint32(40, dataBytes, true)

  let offset = 44
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]))
    const value = clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff)
    view.setInt16(offset, value, true)
    offset += 2
  }

  return new Blob([buffer], { type: 'audio/wav' })
}
