import { describe, expect, it } from 'vitest'
import { STEPS } from './wizardSteps'

describe('新建向导步骤', () => {
  it('只有三步：模板、基本信息、角色', () => {
    expect(STEPS.map((item) => item.key)).toEqual(['template', 'info', 'characters'])
  })

  it('步骤标题为中文', () => {
    expect(STEPS.map((item) => item.title)).toEqual(['选择模板', '基本信息', '选择角色'])
  })
})
