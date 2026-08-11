import axios from 'axios'
import { GATEWAY_URL } from '../utils/gateway'

// 独立实例：认证端点不能用 client.ts（会触发其 401 刷新循环）。
const authClient = axios.create({ baseURL: GATEWAY_URL })

export interface UserInfo {
  id: string
  email: string
  nickname: string
  roles: string[]
  status: string
}

export interface LoginResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  user: UserInfo
}

export interface RefreshResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
}

export async function register(email: string, password: string, nickname: string): Promise<unknown> {
  const { data } = await authClient.post('/api/demo/auth/register', { email, password, nickname })
  return data
}

export async function login(email: string, password: string): Promise<LoginResponse> {
  const { data } = await authClient.post('/api/demo/auth/login', { email, password })
  return data
}

export async function refreshToken(refresh_token: string): Promise<RefreshResponse> {
  const { data } = await authClient.post('/api/demo/auth/refresh-token', { refresh_token })
  return data
}

export async function logout(refresh_token: string, access_token: string): Promise<void> {
  // 登出需鉴权：带 access token；用独立实例避免触发 client.ts 的 401 刷新循环。
  await authClient.post('/api/demo/auth/logout', { refresh_token }, {
    headers: { Authorization: `Bearer ${access_token}` },
  })
}
