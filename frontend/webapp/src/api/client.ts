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

// 响应拦截器：401 用 refreshPromise 单例去重，避免并发请求重复刷新。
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
      router.push('/login')
      return Promise.reject(err)
    }

    return Promise.reject(err)
  },
)

export default client
