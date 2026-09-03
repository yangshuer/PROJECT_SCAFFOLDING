import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// C 端 webapp：dev 走 vite proxy 打开发网关(8080)；prod 由 VITE_GATEWAY_URL 注入绝对地址直连。
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    host: true,
    // dev 响应禁缓存：防止浏览器/反代缓存 Vite 模块导致改代码不生效
    headers: { 'Cache-Control': 'no-store' },
    proxy: {
      '/api': {
        target: 'http://localhost:8080',
        changeOrigin: true,
      },
    },
  },
})
