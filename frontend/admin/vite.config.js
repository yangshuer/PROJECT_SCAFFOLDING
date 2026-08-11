import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
// B 端 admin：dev 走 vite proxy 打开发网关(8080)；prod 由 VITE_GATEWAY_URL 注入。
export default defineConfig({
    plugins: [vue()],
    server: {
        port: 5173,
        host: true,
        proxy: {
            '/api': {
                target: 'http://localhost:8080',
                changeOrigin: true,
            },
        },
    },
});
