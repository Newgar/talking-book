import type { GenerationJob } from '../../shared/types'

export interface PollJobOptions {
  /** 两次查询之间的等待毫秒数，默认 3000ms。 */
  interval?: number
  /** 总超时毫秒数，默认 10 分钟；超时后停止轮询并报错。 */
  timeout?: number
  /** 取消等待（例如组件卸载），会抛出 JobAbortedError 并停止计时。 */
  signal?: AbortSignal
  /** 每次拿到任务状态时回调，用于更新进度条。 */
  onUpdate?: (job: GenerationJob) => void
}

export class JobFailedError extends Error {
  readonly job: GenerationJob

  constructor(job: GenerationJob) {
    const detail = (job.message || '').trim()
    const done = jobPageCount(job.pages_done)
    const failed = jobPageCount(job.pages_failed)
    const base = `生成失败（已完成 ${done} 页，失败 ${failed} 页）`
    super(detail ? (/[\u4e00-\u9fa5]/.test(detail) ? detail : `${base}：${detail}`) : base)
    this.name = 'JobFailedError'
    this.job = job
  }
}

export class JobTimeoutError extends Error {
  readonly job: GenerationJob | null

  constructor(timeoutMs: number, job: GenerationJob | null) {
    const seconds = Math.max(1, Math.round(timeoutMs / 1000))
    super(`生成超时（已等待 ${seconds} 秒），任务可能仍在后台执行，请稍后刷新查看`)
    this.name = 'JobTimeoutError'
    this.job = job
  }
}

export class JobAbortedError extends Error {
  constructor() {
    super('已取消等待生成结果')
    this.name = 'JobAbortedError'
  }
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)))
}

/** 轮询 GET /jobs/{id}：done 返回、failed/超时/取消抛错，调用方负责提示。 */
export async function pollJob(
  getJob: (jobId: string) => Promise<GenerationJob>,
  jobId: string,
  options: PollJobOptions = {}
): Promise<GenerationJob> {
  const interval = Math.max(0, options.interval ?? 3000)
  const timeout = Math.max(0, options.timeout ?? 10 * 60 * 1000)
  const startedAt = Date.now()
  let last: GenerationJob | null = null

  for (;;) {
    if (options.signal?.aborted) {
      throw new JobAbortedError()
    }

    const job = await getJob(jobId)
    last = job
    options.onUpdate?.(job)

    if (job.status === 'done') {
      return job
    }
    if (job.status === 'failed' || job.status === 'cancelled') {
      throw new JobFailedError(job)
    }

    const elapsed = Date.now() - startedAt
    if (elapsed >= timeout) {
      throw new JobTimeoutError(timeout, last)
    }

    await delay(Math.min(interval, timeout - elapsed))
  }
}

/** 把后端的 0–1 或 0–100 进度统一成 0–100 的整数。 */
export function jobProgressPercent(job: Pick<GenerationJob, 'progress'>): number {
  const raw = Number(job.progress)
  if (!Number.isFinite(raw)) return 0
  const value = raw <= 1 ? raw * 100 : raw
  return Math.max(0, Math.min(100, Math.round(value)))
}

/** pages_done / pages_failed 既可能是页码数组，也可能直接是数量。 */
export function jobPageCount(value: number | number[] | undefined | null): number {
  if (Array.isArray(value)) return value.length
  const count = Number(value)
  return Number.isFinite(count) ? count : 0
}

/**
 * 按已返回页数计算进度：`(完成 + 失败) / total * 100`。
 * 后端没有 total（旧版本）或 total 无效时，回退到后端的粗粒度 progress。
 */
export function jobProgressFromPages(
  job: Pick<GenerationJob, 'progress' | 'pages_done' | 'pages_failed' | 'total'>
): number {
  const total = Number(job.total)
  if (!Number.isFinite(total) || total <= 0) {
    return jobProgressPercent(job)
  }
  const completed = jobPageCount(job.pages_done) + jobPageCount(job.pages_failed)
  const percent = (completed / total) * 100
  return Math.max(0, Math.min(100, Math.round(percent)))
}
