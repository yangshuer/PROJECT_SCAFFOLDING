/**
 * 时间格式化工具
 *
 * 后端 datetime 列均为 `DateTime(timezone=True)`（aware），序列化统一走
 * `to_beijing(x).isoformat()`，输出形如 `2026-06-08T14:30:00+08:00`。
 *
 * 注意：不要对后端返回的 ISO 串再追加 `'Z'` —— 该串已带时区偏移，追加会
 * 产生非法 ISO（`...+08:00Z`）导致 `new Date()` 返回 Invalid Date，最终
 * 渲染出 `NaN-NaN-NaN NaN:NaN:NaN`。直接 `new Date(iso)` 即可正确解析。
 */

/**
 * 把后端 ISO 时间串格式化为北京时间 `YYYY-MM-DD HH:mm:ss`。
 * 兼容 `+08:00` / `+00:00` / 末尾 `Z` 等任意 aware 格式；非法或空值返回 '-'。
 */
export function formatDateTime(dateStr: string | number | null | undefined): string {
  if (dateStr === null || dateStr === undefined || dateStr === '') return '-'
  const d = new Date(dateStr)
  if (isNaN(d.getTime())) return '-'
  // 用 Asia/Shanghai 时区提取各分量，与后端「统一北京时间」语义一致
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
    .format(d)
    .replace(/\//g, '-')
}
