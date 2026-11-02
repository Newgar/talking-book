/**
 * 登录相关接口
 *
 * 后端契约：POST /admin/login { username, password } → { token, token_type, user }
 */

import request from "@/utils/request";
import type { LoginRequest, LoginResult } from "./types";

const AuthAPI = {
  login(data: LoginRequest) {
    return request<LoginResult>({
      url: "/admin/login",
      method: "post",
      data,
    });
  },
};

export default AuthAPI;

export * from "./types";
