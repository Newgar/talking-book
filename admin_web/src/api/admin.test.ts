import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/utils/request", () => ({
  default: vi.fn(),
}));

import request from "@/utils/request";
import { adjustUserPoints, fetchUsage, fetchUsers, login } from "./admin";
import { buildErrorMessage } from "@/utils/http-error";

const mockedRequest = vi.mocked(request);

describe("admin api", () => {
  beforeEach(() => {
    mockedRequest.mockReset();
  });

  it("登录走 POST /admin/login", async () => {
    mockedRequest.mockResolvedValueOnce({ token: "token-1", user: null });

    await login({ username: "admin", password: "admin123" });

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/login",
      method: "post",
      data: { username: "admin", password: "admin123" },
    });
  });

  it("用户列表走 GET /admin/users 并解包 users", async () => {
    mockedRequest.mockResolvedValueOnce({
      total: 1,
      users: [{ id: 1, nickname: "设备用户", role: "user", points_balance: 10 }],
    });

    const result = await fetchUsers(20, 40);

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/users?limit=20&offset=40",
      method: "get",
    });
    expect(result.total).toBe(1);
    expect(result.items[0]?.nickname).toBe("设备用户");
  });

  it("调整积分走 POST /admin/users/{id}/points", async () => {
    mockedRequest.mockResolvedValueOnce({ user_id: 7, points_balance: 120 });

    await adjustUserPoints(7, 20, "活动赠送");

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/users/7/points",
      method: "post",
      data: { amount: 20, note: "活动赠送" },
    });
  });

  it("用量明细走 GET /admin/usage 并携带筛选条件", async () => {
    mockedRequest.mockResolvedValueOnce({ total: 0, items: [] });

    const result = await fetchUsage({
      userId: 3,
      modality: "image",
      from: "2026-11-01",
      to: "2026-11-02",
      limit: 50,
      offset: 0,
    });

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/usage?user_id=3&modality=image&from=2026-11-01&to=2026-11-02&limit=50&offset=0",
      method: "get",
    });
    expect(result.items).toEqual([]);
  });
});

describe("中文错误提示", () => {
  it("后端中文 detail 直接展示", () => {
    expect(buildErrorMessage(401, { detail: "管理员用户名或密码不正确" })).toBe(
      "管理员用户名或密码不正确",
    );
  });

  it("无 detail 时使用状态码中文说明", () => {
    expect(buildErrorMessage(500, null)).toBe("服务器内部错误（状态码 500）");
  });

  it("英文 detail 追加中文状态说明", () => {
    expect(buildErrorMessage(400, { detail: "bad request" })).toBe("请求参数有误（bad request）");
  });

  it("兼容 FastAPI 校验错误数组", () => {
    expect(buildErrorMessage(422, { detail: [{ msg: "字段不能为空" }] })).toBe("字段不能为空");
  });
});
