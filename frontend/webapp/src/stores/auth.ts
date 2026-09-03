import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import {
  login as apiLogin,
  refreshToken as apiRefreshToken,
  logout as apiLogout,
  type UserInfo,
} from '../api/auth'

// localStorage key 前缀（webapp 端）；admin 端用 scaffold_admin_*。
const TOKEN_KEY = 'scaffold_webapp_access_token'
const REFRESH_KEY = 'scaffold_webapp_refresh_token'
const USER_KEY = 'scaffold_webapp_user'

export const useAuthStore = defineStore('auth', () => {
  const accessToken = ref(localStorage.getItem(TOKEN_KEY) || '')
  const refreshTokenValue = ref(localStorage.getItem(REFRESH_KEY) || '')
  const user = ref<UserInfo | null>(JSON.parse(localStorage.getItem(USER_KEY) || 'null'))

  const isAuthenticated = computed(() => !!accessToken.value && !!user.value)

  function _save() {
    localStorage.setItem(TOKEN_KEY, accessToken.value)
    localStorage.setItem(REFRESH_KEY, refreshTokenValue.value)
    localStorage.setItem(USER_KEY, JSON.stringify(user.value))
  }

  function _clear() {
    accessToken.value = ''
    refreshTokenValue.value = ''
    user.value = null
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(REFRESH_KEY)
    localStorage.removeItem(USER_KEY)
  }

  async function login(email: string, password: string) {
    const res = await apiLogin(email, password)
    accessToken.value = res.access_token
    refreshTokenValue.value = res.refresh_token
    user.value = res.user
    _save()
  }

  // 单例 refresh：并发请求同时 401 时只发一次刷新，其余复用同一个 Promise。
  let refreshPromise: Promise<boolean> | null = null

  async function tryRefreshToken(): Promise<boolean> {
    if (refreshPromise) return refreshPromise
    refreshPromise = _doRefresh()
    try {
      return await refreshPromise
    } finally {
      refreshPromise = null
    }
  }

  async function _doRefresh(): Promise<boolean> {
    if (!refreshTokenValue.value) {
      // 无 refresh token 的会话不可恢复——与服务端拒绝刷新同语义，
      // 必须清空本地状态，否则路由守卫仍视为已登录、把 /login 弹回业务页
      _clear()
      return false
    }
    try {
      const res = await apiRefreshToken(refreshTokenValue.value)
      accessToken.value = res.access_token
      refreshTokenValue.value = res.refresh_token
      _save()
      return true
    } catch {
      _clear()
      return false
    }
  }

  async function logout() {
    try {
      if (refreshTokenValue.value && accessToken.value) {
        await apiLogout(refreshTokenValue.value, accessToken.value)
      }
    } catch {
      // 忽略登出 API 错误
    }
    _clear()
  }

  function isTokenExpired(): boolean {
    // JWT exp 提前 60s 视为过期，留出刷新窗口。
    try {
      const payload = accessToken.value.split('.')[1]
      const decoded = JSON.parse(atob(payload))
      return decoded.exp * 1000 < Date.now() + 60_000
    } catch {
      return true
    }
  }

  async function ensureValidToken(): Promise<boolean> {
    if (!accessToken.value) return false
    if (!isTokenExpired()) return true
    return tryRefreshToken()
  }

  return {
    accessToken,
    refreshTokenValue,
    user,
    isAuthenticated,
    login,
    logout,
    tryRefreshToken,
    isTokenExpired,
    ensureValidToken,
  }
})
