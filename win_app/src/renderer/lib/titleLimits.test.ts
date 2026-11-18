import { describe, expect, it } from 'vitest'
import { COVER_TITLE_CN_MAX, COVER_TITLE_EN_MAX, clampCoverTitle } from './titleLimits'

describe('封面标题长度上限', () => {
  it('中文标题上限为 10 个字符', () => {
    expect(COVER_TITLE_CN_MAX).toBe(10)
  })

  it('英文标题上限为 28 个字符', () => {
    expect(COVER_TITLE_EN_MAX).toBe(28)
  })
})

describe('clampCoverTitle', () => {
  it('中文超过 10 个字符时截断', () => {
    expect(clampCoverTitle('动物园里快乐的一天呀呀', COVER_TITLE_CN_MAX)).toBe('动物园里快乐的一天呀')
  })

  it('英文超过 28 个字符时截断', () => {
    const title = 'A Wonderful Day at the City Zoo'
    expect(clampCoverTitle(title, COVER_TITLE_EN_MAX)).toBe(title.slice(0, 28))
  })

  it('英文空格计入长度', () => {
    const title = 'A Wonderful Day at the Zoo!!!'
    expect(title).toHaveLength(29)
    expect(clampCoverTitle(title, COVER_TITLE_EN_MAX)).toHaveLength(28)
    expect(clampCoverTitle(title, COVER_TITLE_EN_MAX)).toBe('A Wonderful Day at the Zoo!!')
  })

  it('未超长时原样返回', () => {
    expect(clampCoverTitle('动物园的一天', COVER_TITLE_CN_MAX)).toBe('动物园的一天')
    expect(clampCoverTitle('A Day at the Zoo', COVER_TITLE_EN_MAX)).toBe('A Day at the Zoo')
  })

  it('空字符串原样返回', () => {
    expect(clampCoverTitle('', COVER_TITLE_CN_MAX)).toBe('')
    expect(clampCoverTitle('', COVER_TITLE_EN_MAX)).toBe('')
  })

  it('保留首尾空格，不做 trim', () => {
    expect(clampCoverTitle('  A Day at the Zoo  ', COVER_TITLE_EN_MAX)).toBe('  A Day at the Zoo  ')
  })
})
