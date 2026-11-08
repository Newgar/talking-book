/** 新建向导步骤：模板 → 基本信息 → 角色，生成大纲后直接进入编辑器。 */
export type Step = 'template' | 'info' | 'characters'

export const STEPS: { key: Step; title: string }[] = [
  { key: 'template', title: '选择模板' },
  { key: 'info', title: '基本信息' },
  { key: 'characters', title: '选择角色' }
]
