import type { BookPage, TaskState } from '../../shared/types'
import type { BadgeTone } from '../components/ui'

export interface BookStats {
  pages: number
  scriptDone: number
  imageDone: number
  audioDone: number
  percent: number
  label: string
  tone: BadgeTone
}

export function summarizePages(pages: BookPage[]): BookStats {
  const total = pages.length
  const scriptDone = pages.filter((page) => page.status?.script === 'done').length
  const imageDone = pages.filter((page) => page.status?.image === 'done').length
  const audioDone = pages.filter((page) => page.status?.audio === 'done').length
  const percent = total
    ? Math.round(((scriptDone + imageDone + audioDone) / (total * 3)) * 100)
    : 0

  let label = '待生成'
  let tone: BadgeTone = 'muted'
  if (!total) {
    label = '暂无页面'
  } else if (percent >= 100) {
    label = '已完成'
    tone = 'ok'
  } else if (scriptDone === 0 && imageDone === 0 && audioDone === 0) {
    label = '待生成'
  } else if (imageDone === total && audioDone === total) {
    label = '已完成'
    tone = 'ok'
  } else if (imageDone === total) {
    label = '图片完成，待配音'
    tone = 'warn'
  } else {
    label = '制作中'
    tone = 'warn'
  }

  return { pages: total, scriptDone, imageDone, audioDone, percent, label, tone }
}

const STATE_LABELS: Record<TaskState, string> = {
  pending: '待生成',
  running: '生成中',
  done: '已完成',
  failed: '失败'
}

const STATE_TONES: Record<TaskState, BadgeTone> = {
  pending: 'muted',
  running: 'warn',
  done: 'ok',
  failed: 'error'
}

export function stateLabel(state: TaskState | undefined): string {
  return state ? STATE_LABELS[state] ?? '未知' : '待生成'
}

export function stateTone(state: TaskState | undefined): BadgeTone {
  return state ? STATE_TONES[state] ?? 'muted' : 'muted'
}
