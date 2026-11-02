import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AxiosError,
  type AxiosAdapter,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from "axios";

import request, { http, setUnauthorizedHandler } from "./request";
import { AuthStorage } from "./auth";
import { STORAGE_KEYS } from "@/constants";

function unauthorizedAdapter(config: InternalAxiosRequestConfig): Promise<AxiosResponse> {
  const response: AxiosResponse = {
    data: { detail: "登录已过期，请重新登录" },
    status: 401,
    statusText: "Unauthorized",
    headers: {},
    config,
  };
  return Promise.reject(new AxiosError("Unauthorized", "ERR_BAD_REQUEST", config, undefined, response));
}

describe("request 401 处理", () => {
  afterEach(() => {
    http.defaults.adapter = "xhr";
    AuthStorage.clearAuth();
    setUnauthorizedHandler(() => undefined);
  });

  it("清理本地 token 并调用未授权处理器", async () => {
    AuthStorage.setTokens("token-abc", "", true);
    expect(AuthStorage.getAccessToken()).toBe("token-abc");

    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    http.defaults.adapter = unauthorizedAdapter as AxiosAdapter;

    await expect(request({ url: "/admin/users", method: "get" })).rejects.toThrow(
      "登录已过期，请重新登录",
    );

    expect(handler).toHaveBeenCalledTimes(1);
    expect(AuthStorage.getAccessToken()).toBe("");
    expect(localStorage.getItem(STORAGE_KEYS.ACCESS_TOKEN)).toBeNull();
    expect(sessionStorage.getItem(STORAGE_KEYS.ACCESS_TOKEN)).toBeNull();
  });
});
