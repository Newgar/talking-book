import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GenerationJob } from '../../shared/types'
import {
  JobAbortedError,
  JobFailedError,
  JobTimeoutError,
  jobPageCount,
  jobProgressFromPages,
  jobProgressPercent,
  pollJob
} from './pollJob'

function job(overrides: Partial<GenerationJob> = {}): GenerationJob {
  return {
    id: 'job-1',
    kind: 'images',
    status: 'running',
    progress: 0,
    pages_done: 0,
    pages_failed: 0,
    ...overrides
  }
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('pollJob', () => {
  it('状态 done 时返回任务并停止轮询', async () => {
    const getJob = vi
      .fn<(jobId: string) => Promise<GenerationJob>>()
      .mockResolvedValueOnce(job({ progress: 0 }))
      .mockResolvedValueOnce(job({ progress: 50, pages_done: 1 }))
      .mockResolvedValueOnce(job({ status: 'done', progress: 100, pages_done: 2 }))
    const onUpdate = vi.fn()

    const promise = pollJob(getJob, 'job-1', { interval: 10, timeout: 1000, onUpdate })
    await vi.advanceTimersByTimeAsync(100)

    await expect(promise).resolves.toMatchObject({ status: 'done', progress: 100 })
    expect(getJob).toHaveBeenCalledTimes(3)
    expect(onUpdate).toHaveBeenCalledTimes(3)
    expect(onUpdate.mock.calls[0][0].status).toBe('running')
    expect(onUpdate.mock.calls[2][0].status).toBe('done')
  })

  it('状态 failed 时抛出 JobFailedError 并带上中文提示', async () => {
    const getJob = vi
      .fn<(jobId: string) => Promise<GenerationJob>>()
      .mockResolvedValue(job({ status: 'failed', message: '云端额度不足', pages_failed: 1 }))

    const promise = pollJob(getJob, 'job-1', { interval: 10, timeout: 1000 })
    const assertion = expect(promise).rejects.toBeInstanceOf(JobFailedError)
    await vi.advanceTimersByTimeAsync(50)
    await assertion

    await expect(promise).rejects.toThrow('云端额度不足')
    expect(getJob).toHaveBeenCalledTimes(1)
  })

  it('超过超时时间时抛出 JobTimeoutError', async () => {
    const getJob = vi
      .fn<(jobId: string) => Promise<GenerationJob>>()
      .mockResolvedValue(job({ progress: 10 }))

    const promise = pollJob(getJob, 'job-1', { interval: 50, timeout: 100 })
    const assertion = expect(promise).rejects.toBeInstanceOf(JobTimeoutError)
    await vi.advanceTimersByTimeAsync(500)
    await assertion

    await expect(promise).rejects.toThrow('生成超时')
    expect(getJob.mock.calls.length).toBeGreaterThanOrEqual(2)
  })

  it('已取消的信号不会发起请求', async () => {
    const getJob = vi.fn<(jobId: string) => Promise<GenerationJob>>()
    const controller = new AbortController()
    controller.abort()

    await expect(
      pollJob(getJob, 'job-1', { interval: 10, timeout: 1000, signal: controller.signal })
    ).rejects.toBeInstanceOf(JobAbortedError)
    expect(getJob).not.toHaveBeenCalled()
  })

  it('后端 status=cancelled 时按失败处理', async () => {
    const getJob = vi
      .fn<(jobId: string) => Promise<GenerationJob>>()
      .mockResolvedValue(job({ status: 'cancelled', message: '云端任务已取消' }))

    const promise = pollJob(getJob, 'job-1', { interval: 10, timeout: 1000 })
    const assertion = expect(promise).rejects.toBeInstanceOf(JobFailedError)
    await vi.advanceTimersByTimeAsync(20)
    await assertion
    await expect(promise).rejects.toThrow('云端任务已取消')
  })
})

describe('jobProgressPercent', () => {
  it('兼容 0–1 与 0–100 两种进度', () => {
    expect(jobProgressPercent({ progress: 0.42 })).toBe(42)
    expect(jobProgressPercent({ progress: 42 })).toBe(42)
    expect(jobProgressPercent({ progress: 120 })).toBe(100)
    expect(jobProgressPercent({ progress: Number.NaN })).toBe(0)
  })
})

describe('jobProgressFromPages', () => {
  function pageJob(overrides: Partial<GenerationJob> = {}): GenerationJob {
    return job({ progress: 0, pages_done: 0, pages_failed: 0, total: 12, ...overrides })
  }

  it('按已返回页数占总页数计算', () => {
    expect(jobProgressFromPages(pageJob({ pages_done: [] }))).toBe(0)
    expect(jobProgressFromPages(pageJob({ pages_done: [1, 2, 3] }))).toBe(25)
    expect(jobProgressFromPages(pageJob({ pages_done: Array.from({ length: 12 }, (_, i) => i + 1) }))).toBe(
      100
    )
  })

  it('失败页也计入进度', () => {
    expect(jobProgressFromPages(pageJob({ pages_done: [1], pages_failed: [2] }))).toBe(17)
  })

  it('total 缺失或无效时回退后端进度', () => {
    expect(
      jobProgressFromPages(pageJob({ total: undefined, progress: 42, pages_done: [1] }))
    ).toBe(42)
    expect(jobProgressFromPages(pageJob({ total: 0, progress: 0.6, pages_done: [1] }))).toBe(60)
    expect(jobProgressFromPages(pageJob({ total: -3, progress: 15, pages_done: [1] }))).toBe(15)
  })

  it('完成页数超过 total 时截断到 100', () => {
    expect(jobProgressFromPages(pageJob({ total: 3, pages_done: [1, 2, 3], pages_failed: [4] }))).toBe(
      100
    )
  })

  it('pages_done / pages_failed 为数量时同样生效', () => {
    expect(jobProgressFromPages(pageJob({ total: 10, pages_done: 3, pages_failed: 2 }))).toBe(50)
  })
})

describe('jobPageCount', () => {
  it('兼容页码数组与数量', () => {
    expect(jobPageCount([1, 3, 5])).toBe(3)
    expect(jobPageCount(3)).toBe(3)
    expect(jobPageCount([])).toBe(0)
    expect(jobPageCount(undefined)).toBe(0)
  })
})
