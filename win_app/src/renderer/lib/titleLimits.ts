/** 封面中文标题最多 10 个汉字。 */
export const COVER_TITLE_CN_MAX = 10

/** 封面英文标题含空格最多 28 个字符，保证导出时单行显示。 */
export const COVER_TITLE_EN_MAX = 28

/**
 * 按最大长度截断封面标题。
 * 只做 slice，不 trim：保留用户输入中的空格，空格计入英文长度。
 */
export function clampCoverTitle(value: string, max: number): string {
  return value.slice(0, max)
}
