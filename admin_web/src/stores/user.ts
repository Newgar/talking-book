import { store } from "@/stores";

import AuthAPI from "@/api/auth";
import type { LoginRequest } from "@/api/auth";
import type { AdminUser } from "@/api/admin/types";

import { AuthStorage } from "@/utils/auth";
import { Storage } from "@/utils/storage";
import { STORAGE_KEYS } from "@/constants";
import router from "@/router";

/** 未登录/读取失败时的占位用户，避免布局模板访问空对象。 */
const createEmptyUser = (): AdminUser => ({
  id: 0,
  nickname: "管理员",
  role: "admin",
  points_balance: 0,
  usage_total_points: 0,
  usage_total_calls: 0,
});

function readStoredUser(): AdminUser {
  const stored = Storage.get<AdminUser | null>(STORAGE_KEYS.ADMIN_USER, null);
  return stored && typeof stored === "object" ? stored : createEmptyUser();
}

/**
 * 管理管理员会话与用户资料。
 *
 * 登录接口已返回 user，后台不再请求不存在的 getUserInfo。
 */
export const useUserStore = defineStore("user", () => {
  const userInfo = ref<AdminUser>(readStoredUser());

  /** 登录并保存令牌与用户快照。 */
  async function login(payload: LoginRequest): Promise<AdminUser> {
    const result = await AuthAPI.login(payload);
    AuthStorage.setTokens(result.token, "", true);
    userInfo.value = result.user ?? createEmptyUser();
    Storage.set(STORAGE_KEYS.ADMIN_USER, userInfo.value);
    return userInfo.value;
  }

  /** 退出登录（后端无登出接口，仅清理本地会话）。 */
  async function logout(): Promise<string | null> {
    resetUserState();
    return null;
  }

  function resetUserState(): void {
    AuthStorage.clearAuth();
    Storage.remove(STORAGE_KEYS.ADMIN_USER);
    userInfo.value = createEmptyUser();
  }

  /** 清理用户、路由与页签状态。 */
  function resetAllState(): void {
    resetUserState();
    router.replace("/login");
  }

  function isLoggedIn(): boolean {
    return !!AuthStorage.getAccessToken();
  }

  return {
    userInfo,
    isLoggedIn,
    login,
    logout,
    resetUserState,
    resetAllState,
  };
});

/** 在组件外部使用 UserStore 的钩子函数。 */
export function useUserStoreHook() {
  return useUserStore(store);
}
