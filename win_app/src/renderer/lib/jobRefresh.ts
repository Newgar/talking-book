import { jobPageCount } from './pollJob'

/**
 * 整批生成时计算本次应记录的完成页数：
 * 只有当 `pages_done` 比上次记录更多时才返回新值，否则保持原值。
 * 兼容 `pages_done` 是页码数组或数量两种形态。
 */
export function nextRefreshDone(
  previousDone: number,
  job: { pages_done?: number | number[] }
): number {
  const current = jobPageCount(job.pages_done)
  return current > previousDone ? current : previousDone
}
