import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { clearToken, getToken, request, setToken } from '../api/client'
import type { AdminUser, LoginPayload, LoginResult } from '../types'

const USER_KEY = 'admin_user'

/** 后台在云端登录时使用的固定机器标识，避免管理员浏览器被识别成新设备。 */
const ADMIN_MACHINE_CODE = 'admin-web'

function readUser(): AdminUser | null {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? (JSON.parse(raw) as AdminUser) : null
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string>(getToken())
  const user = ref<AdminUser | null>(readUser())
  const loading = ref(false)

  const isLoggedIn = computed(() => token.value.length > 0)

  async function login(payload: LoginPayload): Promise<LoginResult> {
    loading.value = true
    try {
      const result = await request<LoginResult>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: payload.email,
          password: payload.password,
          machine_code: payload.machine_code ?? ADMIN_MACHINE_CODE,
        }),
      })

      if (!result || !result.token) {
        throw new Error('登录失败：服务器未返回 token')
      }

      setToken(result.token)
      token.value = result.token
      user.value = result.user ?? null
      if (result.user) {
        localStorage.setItem(USER_KEY, JSON.stringify(result.user))
      }
      return result
    } finally {
      loading.value = false
    }
  }

  function logout(): void {
    clearToken()
    token.value = ''
    user.value = null
    try {
      localStorage.removeItem(USER_KEY)
    } catch {
      /* 忽略存储异常 */
    }
  }

  return { token, user, loading, isLoggedIn, login, logout }
})
