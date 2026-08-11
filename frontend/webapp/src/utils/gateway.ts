/**
 * 网关地址统一出口（env 注入）。
 *
 * - 生产（.env.production 设了 VITE_GATEWAY_URL）：返回绝对地址，浏览器跨域直连 gateway。
 *   gateway 已全局放行 CORS。
 * - 开发（未设 VITE_GATEWAY_URL）：返回空串 —— axios baseURL=空 → 相对路径走
 *   vite.config.ts 的 /api proxy（target localhost:8080）。
 */
export const GATEWAY_URL = import.meta.env.VITE_GATEWAY_URL || ''

/** 拼接 HTTP/SSE 地址：dev 同源相对、prod 绝对 */
export function apiUrl(path: string): string {
  return GATEWAY_URL + path
}
