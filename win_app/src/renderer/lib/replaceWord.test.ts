import { describe, expect, it } from 'vitest'
import type { BookPage } from '../../shared/types'
import { duplicateWordMessage, findDuplicateWord, findDuplicateWords } from './replaceWord'

function makePage(overrides: Partial<BookPage> = {}): BookPage {
  return {
    number: 1,
    character_ids: ['peppa'],
    word_cn: '大象',
    word_en: 'Elephant',
    visual_description: '佩奇在动物园看大象',
    image_prompt: 'peppa at the zoo, elephant',
    transcript_cn: '这是大象',
    image: 'images/1.png',
    audio: 'audio/1.mp3',
    status: { script: 'done', image: 'done', audio: 'done' },
    ...overrides
  }
}

function makePages(words: string[]): BookPage[] {
  return words.map((word, index) => makePage({ number: index + 1, word_cn: word }))
}

describe('findDuplicateWord', () => {
  it('其它页有完全相同的单词时返回该页页码', () => {
    const pages = makePages(['大象', '消防车', '小猫'])
    expect(findDuplicateWord('消防车', pages, 1)).toBe(2)
  })

  it('输入单词带前后空格时仍能命中', () => {
    const pages = makePages(['大象', '消防车', '小猫'])
    expect(findDuplicateWord('  消防车  ', pages, 3)).toBe(2)
  })

  it('页面单词带前后空格时仍能命中', () => {
    const pages = makePages(['大象', '  消防车 ', '小猫'])
    expect(findDuplicateWord('消防车', pages, 1)).toBe(2)
  })

  it('当前页不参与查重', () => {
    const pages = makePages(['大象', '消防车', '小猫'])
    expect(findDuplicateWord('大象', pages, 1)).toBeNull()
  })

  it('空单词不参与查重', () => {
    const pages = makePages(['大象', '', '小猫'])
    expect(findDuplicateWord('', pages, 3)).toBeNull()
    expect(findDuplicateWord('   ', pages, 3)).toBeNull()
  })

  it('「待填写」与「TBD」占位单词不参与查重', () => {
    const pages = makePages(['待填写', 'TBD', '小猫'])
    expect(findDuplicateWord('待填写', pages, 3)).toBeNull()
    expect(findDuplicateWord('TBD', pages, 3)).toBeNull()
  })

  it('区分大小写且不做模糊匹配', () => {
    const pages = makePages(['Elephant', '小象'])
    expect(findDuplicateWord('elephant', pages, 2)).toBeNull()
    expect(findDuplicateWord('Eleph', pages, 2)).toBeNull()
    expect(findDuplicateWord('小象啊', pages, 1)).toBeNull()
  })

  it('没有匹配时返回 null', () => {
    const pages = makePages(['大象', '消防车'])
    expect(findDuplicateWord('救护车', pages, 1)).toBeNull()
  })

  it('命中多个时返回第一个匹配页码', () => {
    const pages = makePages(['大象', '消防车', '大象'])
    expect(findDuplicateWord('大象', pages, 2)).toBe(1)
  })
})

describe('findDuplicateWords', () => {
  it('返回所有命中页码，跳过当前页与占位单词', () => {
    const pages = makePages(['大象', 'TBD', '大象', '大象'])
    expect(findDuplicateWords('大象', pages, 1)).toEqual([3, 4])
    expect(findDuplicateWords('  大象 ', pages, 3)).toEqual([1, 4])
  })

  it('没有命中时返回空数组', () => {
    const pages = makePages(['大象', '消防车'])
    expect(findDuplicateWords('救护车', pages, 1)).toEqual([])
  })
})

describe('duplicateWordMessage', () => {
  it('单个页码时文案正确', () => {
    expect(duplicateWordMessage('消防车', [2])).toBe(
      '「消防车」已经是第 2 页的单词，继续生成会出现重复卡片。仍要生成吗？'
    )
  })

  it('多个页码时用顿号连接', () => {
    expect(duplicateWordMessage('消防车', [2, 5])).toBe(
      '「消防车」已经是第 2、5 页的单词，继续生成会出现重复卡片。仍要生成吗？'
    )
  })
})
