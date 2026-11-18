import type { GenerationJob } from '../../shared/types'

/** 只有仍在排队的生图/配音任务才需要在重新进入编辑器时恢复。 */
export function isResumableJob(job: Pick<GenerationJob, 'kind' | 'status'>): boolean {
  if (job.status !== 'pending' && job.status !== 'running') return false
  return job.kind === 'image' || job.kind === 'audio'
}

/**
 * 从项目任务列表里选出最后创建的可恢复任务。
 * `handled` 记录本次会话已恢复过的任务 id，避免静默刷新时重复挂轮询。
 */
export function pickResumableJob(
  jobs: GenerationJob[],
  handled: Iterable<string> = []
): GenerationJob | null {
  const seen = new Set(handled)
  for (let index = jobs.length - 1; index >= 0; index -= 1) {
    const job = jobs[index]
    if (!job || seen.has(job.id)) continue
    if (isResumableJob(job)) return job
  }
  return null
}
