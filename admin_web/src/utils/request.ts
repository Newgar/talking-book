import axios, { type AxiosError, type AxiosRequestConfig } from "axios";
import { ElMessage } from "element-plus";

import { AuthStorage } from "@/utils/auth";
import { ApiError, buildErrorMessage } from "@/utils/http-error";

/**
 * 统一请求封装
 *
 * - 自动携带 `Authorization: Bearer <token>`
 * - 直接返回 FastAPI 的 JSON 响应体
 * - 非 2xx 统一转换为中文 `ApiError` 并提示
 * - 401 清理本地 token 并跳转登录页
 */
export const http = axios.create({
  baseURL: import.meta.env.VITE_API_BASE,
  timeout: 50000,
  headers: { "Content-Type": "application/json;charset=utf-8" },
});

let unauthorizedHandler: () => void = () => {
  const hash = window.location.hash.replace(/^#/, "");
  const current = hash || "/";
  if (!current.startsWith("/login")) {
    window.location.hash = `#/login?redirect=${encodeURIComponent(current)}`;
  }
};

/** 便于测试或宿主环境替换 401 后的处理行为。 */
export function setUnauthorizedHandler(handler: () => void): void {
  unauthorizedHandler = handler;
}

http.interceptors.request.use((config) => {
  const token = AuthStorage.getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

http.interceptors.response.use(
  (response) => response.data,
  (error: AxiosError) => {
    if (axios.isCancel(error)) return Promise.reject(error);

    const response = error.response;

    if (!response) {
      const message = "网络连接失败，请检查后端服务是否启动";
      ElMessage.error(message);
      return Promise.reject(new ApiError(message, 0));
    }

    if (response.status === 401) {
      AuthStorage.clearAuth();
      unauthorizedHandler();
    }

    const message = buildErrorMessage(response.status, response.data);
    ElMessage.error(message);
    return Promise.reject(new ApiError(message, response.status, response.data));
  },
);

/** 发起请求并返回业务响应体。 */
export default function request<T = unknown>(config: AxiosRequestConfig): Promise<T> {
  // 响应拦截器已把 AxiosResponse 替换为响应体，axios 泛型无法表达这一转换
  return http.request(config) as unknown as Promise<T>;
}

export { ApiError, buildErrorMessage, errorMessage } from "@/utils/http-error";
