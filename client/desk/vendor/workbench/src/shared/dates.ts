/**
 * 本地时区的日期小工具。
 *
 * 服务器（每日计划 / 报告按本地“天”归档）和浏览器（任务分组、日期输入）都要
 * `YYYY-MM-DD`，原来各写了一份；放这里保证两边对“今天”的理解一致。
 */

export function localDateString(date = new Date()): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}
