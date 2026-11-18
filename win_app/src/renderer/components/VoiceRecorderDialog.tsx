import { useEffect, useRef, useState } from 'react'
import {
  RECORDING_MAX_SECONDS,
  RECORDING_MIN_SECONDS,
  RECORDING_SCRIPT,
  encodeWav,
  formatDuration
} from '../lib/recording'
import { Modal } from './ui'

const BAR_COUNT = 20
const IDLE_LEVEL = 0.08
const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus']

interface VoiceRecorderDialogProps {
  open: boolean
  onClose: () => void
  onConfirm: (file: File) => void
  busy?: boolean
}

function pickMimeType(): string {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return ''
  }
  return MIME_CANDIDATES.find((type) => MediaRecorder.isTypeSupported(type)) || ''
}

function mixToMono(buffer: AudioBuffer): Float32Array {
  const channels = buffer.numberOfChannels
  if (channels <= 1) return buffer.getChannelData(0)
  const mono = new Float32Array(buffer.length)
  for (let channel = 0; channel < channels; channel += 1) {
    const data = buffer.getChannelData(channel)
    for (let i = 0; i < data.length; i += 1) {
      mono[i] += data[i]
    }
  }
  for (let i = 0; i < mono.length; i += 1) {
    mono[i] /= channels
  }
  return mono
}

export function VoiceRecorderDialog({
  open,
  onClose,
  onConfirm,
  busy = false
}: VoiceRecorderDialogProps) {
  const [recording, setRecording] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [levels, setLevels] = useState<number[]>(() => Array(BAR_COUNT).fill(IDLE_LEVEL))
  const [file, setFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [message, setMessage] = useState('')
  const [converting, setConverting] = useState(false)

  const streamRef = useRef<MediaStream | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const analyserRef = useRef<AnalyserNode | null>(null)
  const audioContextRef = useRef<AudioContext | null>(null)
  const rafRef = useRef<number | null>(null)
  const timerRef = useRef<number | null>(null)
  const startedAtRef = useRef(0)
  const elapsedRef = useRef(0)
  const discardRef = useRef(false)
  const previewUrlRef = useRef('')
  const mountedRef = useRef(true)

  function clearTimer() {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current)
      timerRef.current = null
    }
  }

  function stopMeter() {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    analyserRef.current = null
  }

  function revokePreview() {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current)
      previewUrlRef.current = ''
    }
  }

  /** 停止录音、麦克风与音频图；不负责 onClose。 */
  function stopMedia(discard: boolean) {
    discardRef.current = discard
    clearTimer()
    stopMeter()
    const recorder = recorderRef.current
    if (recorder && recorder.state !== 'inactive') {
      try {
        recorder.stop()
      } catch {
        // 已停止时忽略。
      }
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop())
      streamRef.current = null
    }
    if (audioContextRef.current) {
      void audioContextRef.current.close().catch(() => undefined)
      audioContextRef.current = null
    }
    setRecording(false)
    setLevels(Array(BAR_COUNT).fill(IDLE_LEVEL))
  }

  function resetResult() {
    revokePreview()
    setFile(null)
    setPreviewUrl('')
    setElapsed(0)
    elapsedRef.current = 0
    setMessage('')
  }

  function tick() {
    const seconds = (Date.now() - startedAtRef.current) / 1000
    elapsedRef.current = seconds
    setElapsed(seconds)
    if (seconds >= RECORDING_MAX_SECONDS) {
      stopRecording()
    }
  }

  function startMeter() {
    const samples = new Uint8Array(512)
    const update = (timestamp: number) => {
      const analyser = analyserRef.current
      if (!analyser) return
      analyser.getByteTimeDomainData(samples)
      let sum = 0
      for (let i = 0; i < samples.length; i += 1) {
        const value = (samples[i] - 128) / 128
        sum += value * value
      }
      const rms = Math.sqrt(sum / samples.length)
      const level = Math.min(1, rms * 4)
      setLevels(
        Array.from({ length: BAR_COUNT }, (_, index) => {
          const shape = 0.55 + 0.45 * Math.abs(Math.sin(index * 1.3 + timestamp * 0.004))
          return Math.max(IDLE_LEVEL, Math.min(1, level * shape * 1.6))
        })
      )
      rafRef.current = window.requestAnimationFrame(update)
    }
    rafRef.current = window.requestAnimationFrame(update)
  }

  async function finalizeRecording() {
    const chunks = chunksRef.current
    chunksRef.current = []
    recorderRef.current = null
    if (discardRef.current) return
    if (chunks.length === 0) {
      setMessage('没有录到声音，请重新录制')
      return
    }

    const blob = new Blob(chunks, { type: 'audio/webm' })
    let decodeContext: AudioContext | null = null
    setConverting(true)
    try {
      const arrayBuffer = await blob.arrayBuffer()
      decodeContext = new AudioContext()
      const decoded = await decodeContext.decodeAudioData(arrayBuffer)
      const duration = Number.isFinite(decoded.duration) ? decoded.duration : elapsedRef.current
      if (duration < RECORDING_MIN_SECONDS) {
        setElapsed(duration)
        setMessage(`录音太短，请至少朗读 ${RECORDING_MIN_SECONDS} 秒`)
        setFile(null)
        return
      }

      const wav = encodeWav(mixToMono(decoded), decoded.sampleRate)
      const recorded = new File([wav], `现场录音-${Date.now()}.wav`, { type: 'audio/wav' })
      if (!mountedRef.current || discardRef.current) return

      revokePreview()
      previewUrlRef.current = URL.createObjectURL(wav)
      setElapsed(duration)
      elapsedRef.current = duration
      setPreviewUrl(previewUrlRef.current)
      setMessage('')
      setFile(recorded)
    } catch {
      if (mountedRef.current) {
        setFile(null)
        setMessage('录音处理失败，请重新录制')
      }
    } finally {
      if (decodeContext) {
        void decodeContext.close().catch(() => undefined)
      }
      if (mountedRef.current) setConverting(false)
    }
  }

  async function startRecording() {
    resetResult()
    if (typeof MediaRecorder === 'undefined') {
      setMessage('当前环境不支持录音')
      return
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setMessage('当前环境不支持录音')
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true }
      })
      streamRef.current = stream
      const mimeType = pickMimeType()
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
      recorderRef.current = recorder
      chunksRef.current = []
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) chunksRef.current.push(event.data)
      }
      recorder.onstop = () => {
        void finalizeRecording()
      }

      const audioContext = new AudioContext()
      audioContextRef.current = audioContext
      const analyser = audioContext.createAnalyser()
      analyser.fftSize = 512
      audioContext.createMediaStreamSource(stream).connect(analyser)
      analyserRef.current = analyser

      discardRef.current = false
      startedAtRef.current = Date.now()
      elapsedRef.current = 0
      setElapsed(0)
      setRecording(true)
      recorder.start()
      startMeter()
      timerRef.current = window.setInterval(tick, 500)
    } catch {
      stopMedia(true)
      setMessage('无法访问麦克风，请检查系统权限设置')
    }
  }

  function stopRecording() {
    if (!recorderRef.current || recorderRef.current.state === 'inactive') return
    discardRef.current = false
    clearTimer()
    stopMeter()
    setRecording(false)
    setLevels(Array(BAR_COUNT).fill(IDLE_LEVEL))
    try {
      recorderRef.current.stop()
    } catch {
      setMessage('停止录音失败，请重新录制')
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop())
      streamRef.current = null
    }
    if (audioContextRef.current) {
      void audioContextRef.current.close().catch(() => undefined)
      audioContextRef.current = null
    }
  }

  function handleClose() {
    resetResult()
    stopMedia(true)
    onClose()
  }

  useEffect(() => {
    mountedRef.current = true
    if (!open) return
    setRecording(false)
    setElapsed(0)
    elapsedRef.current = 0
    setLevels(Array(BAR_COUNT).fill(IDLE_LEVEL))
    setMessage('')
    setConverting(false)
    setFile(null)
    setPreviewUrl('')
  }, [open])

  useEffect(() => {
    if (open) return
    resetResult()
    stopMedia(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  useEffect(() => {
    return () => {
      mountedRef.current = false
      discardRef.current = true
      clearTimer()
      stopMeter()
      const recorder = recorderRef.current
      if (recorder && recorder.state !== 'inactive') {
        try {
          recorder.stop()
        } catch {
          // 忽略卸载时的停止异常。
        }
      }
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((track) => track.stop())
        streamRef.current = null
      }
      if (audioContextRef.current) {
        void audioContextRef.current.close().catch(() => undefined)
        audioContextRef.current = null
      }
      revokePreview()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <Modal
      open={open}
      title="现场录音"
      description="朗读下面的文字，录制一段参考音频"
      onClose={handleClose}
      closeOnMask={false}
      className="recorder-modal"
      footer={
        <div className="inline-actions">
          <button type="button" className="button" onClick={handleClose}>
            取消
          </button>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || converting || recording || !file}
            onClick={() => {
              if (file) onConfirm(file)
            }}
          >
            确定
          </button>
        </div>
      }
    >
      <div className="stack">
        <p className="muted small">请用自然的声音朗读，录音需要 2 到 60 秒。</p>
        <div className="recorder-script">{RECORDING_SCRIPT}</div>

        <div className="recorder-wave" aria-hidden="true">
          {levels.map((level, index) => (
            <span
              key={index}
              className={`recorder-bar${recording ? ' active' : ''}`}
              style={{ height: `${Math.round(level * 100)}%` }}
            />
          ))}
        </div>

        <div className="recorder-status">
          <span className={recording ? 'recorder-status-live' : undefined}>
            {recording
              ? `录音中 ${formatDuration(elapsed)}`
              : file
                ? `已录制 ${formatDuration(elapsed)}`
                : '准备就绪'}
          </span>
          <span className="muted small">
            最长 {RECORDING_MAX_SECONDS} 秒，至少 {RECORDING_MIN_SECONDS} 秒
          </span>
        </div>

        {message ? (
          <p className="recorder-message" role="status">
            {message}
          </p>
        ) : null}
        {converting ? <p className="muted small">正在转换为 wav…</p> : null}

        {previewUrl ? <audio className="recorder-preview" controls src={previewUrl} /> : null}

        <div className="inline-actions">
          {recording ? (
            <button type="button" className="button button-danger" onClick={stopRecording}>
              停止录音
            </button>
          ) : (
            <button
              type="button"
              className="button button-primary"
              disabled={busy || converting}
              onClick={() => void startRecording()}
            >
              {file ? '重新录制' : '开始录音'}
            </button>
          )}
        </div>
      </div>
    </Modal>
  )
}
