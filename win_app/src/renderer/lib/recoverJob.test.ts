import { describe, expect, it } from 'vitest'
import type { GenerationJob } from '../../shared/types'
import { isResumableJob, pickResumableJob } from './recoverJob'

function job(overrides: Partial<GenerationJob> = {}): GenerationJob {
  return {
    id: 'job-1',
    kind: 'image',
    status: 'running',
    progress: 0,
    pages_done: [],
    pages_failed: [],
    total: 3,
    ...overrides
  }
}

describe('isResumableJob', () => {
  it('只恢复 image / audio 的 pending 与 running 任务', () => {
    expect(isResumableJob(job())).toBe(true)
    expect(isResumableJob(job({ kind: 'audio', status: 'pending' }))).toBe(true)
    expect(isResumableJob(job({ kind: 'outline' }))).toBe(false)
    expect(isResumableJob(job({ status: 'done' }))).toBe(false)
    expect(isResumableJob(job({ status: 'failed' }))).toBe(false)
    expect(isResumableJob(job({ status: 'cancelled' }))).toBe(false)
  })
})

describe('pickResumableJob', () => {
  it('选择最后创建的可恢复任务', () => {
    const jobs = [
      job({ id: 'first', kind: 'image' }),
      job({ id: 'latest', kind: 'audio' }),
      job({ id: 'finished', kind: 'image', status: 'done' })
    ]
    expect(pickResumableJob(jobs)?.id).toBe('latest')
  })

  it('跳过已经恢复过的任务', () => {
    const jobs = [
      job({ id: 'first' }),
      job({ id: 'second', kind: 'audio' })
    ]
    expect(pickResumableJob(jobs, ['second'])?.id).toBe('first')
    expect(pickResumableJob(jobs, ['first', 'second'])).toBeNull()
  })

  it('没有可恢复任务时返回 null', () => {
    expect(pickResumableJob([])).toBeNull()
    expect(pickResumableJob([job({ status: 'done' }), job({ kind: 'outline' })])).toBeNull()
  })
})
