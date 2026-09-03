// 跨端镜像文件：本文件与 webapp/src/api/client.ts 保持一致（仅经各自 stores 引用不同
// localStorage 前缀），改动必须同步另一端，防止两端口径漂移。
import axios from 'axios'
import { useAuthStore } from '../stores/auth'
import router from '../router'
import { GATEWAY_URL } from '../utils/gateway'

const client = axios.create({ timeout: 30000, baseURL: GATEWAY_URL })

// 请求拦截器：注入 Bearer token；若 token 即将过期（exp < 60s）则主动刷新。
client.interceptors.request.use(async (config) => {
  const auth = useAuthStore()
  if (auth.accessToken && auth.isTokenExpired()) {
    await auth.ensureValidToken()
  }
  if (auth.accessToken) {
    config.headers.Authorization = `Bearer ${auth.accessToken}`
  }
  return config
})

// 响应拦截器：401 用 refreshPromise 单例去重；统一错误 toast。
client.interceptors.response.use(
  (res) => res,
  async (err) => {
    const status = err.response?.status

    if (status === 401 && !err.config._retry) {
      err.config._retry = true
      const auth = useAuthStore()
      const refreshed = await auth.tryRefreshToken()
      if (refreshed) {
        err.config.headers.Authorization = `Bearer ${auth.accessToken}`
        return client(err.config)
      }
      // 刷新失败落入下方统一 401 处理（toast + 跳登录），与 webapp 端行为一致
    }

    const { message } = await import('ant-design-vue')
    if (status === 401) {
      message.error('登录已过期，请重新登录')
      router.push('/login')
    } else if (status === 403) {
      message.error('无权限访问')
    } else if (status && status >= 500) {
      message.error(`服务器错误: ${err.response?.data?.message || status}`)
    } else if (!err.response) {
      message.error('网络连接失败，请检查后端服务')
    }
    return Promise.reject(err)
  },
)

export default client
