import type { BookPage } from '../../shared/types'

/** 不参与查重的占位单词。 */
const PLACEHOLDER_WORDS = new Set(['待填写', 'TBD'])

/** 在其它页中找与 word 完全相同的所有单词，返回页码列表（按页序）。 */
export function findDuplicateWords(
  word: string,
  pages: BookPage[],
  currentNumber: number
): number[] {
  const target = word.trim()
  if (!target) return []

  const matches: number[] = []
  for (const page of pages) {
    if (page.number === currentNumber) continue
    const candidate = (page.word_cn ?? '').trim()
    if (!candidate || PLACEHOLDER_WORDS.has(candidate)) continue
    if (candidate === target) matches.push(page.number)
  }
  return matches
}

/** 在其它页中找与 word 完全相同的单词，返回页码或 null。 */
export function findDuplicateWord(
  word: string,
  pages: BookPage[],
  currentNumber: number
): number | null {
  const matches = findDuplicateWords(word, pages, currentNumber)
  return matches.length > 0 ? matches[0] : null
}

/** 生成重复单词的二次确认文案，例如「消防车」已经是第 2、5 页的单词… */
export function duplicateWordMessage(word: string, pages: number[]): string {
  const numbers = pages.join('、')
  return `「${word.trim()}」已经是第 ${numbers} 页的单词，继续生成会出现重复卡片。仍要生成吗？`
}
