import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { clearToken, getToken, request, setToken } from '../api/client'
import type { AdminUser, LoginPayload, LoginResult } from '../types'

const USER_KEY = 'admin_user'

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
      const result = await request<LoginResult>('/admin/login', {
        method: 'POST',
        body: JSON.stringify({
          username: payload.username.trim(),
          password: payload.password,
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
