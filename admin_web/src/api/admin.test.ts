import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/utils/request", () => ({
  default: vi.fn(),
}));

import request from "@/utils/request";
import {
  adjustUserPoints,
  buildUsagePath,
  buildUsersPath,
  buildWalletPath,
  createStyle,
  fetchPrices,
  fetchStyles,
  fetchUsage,
  fetchUsers,
  login,
  savePrice,
} from "./admin";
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

    const result = await fetchUsers({ limit: 20, offset: 40 });

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/users?limit=20&offset=40",
      method: "get",
    });
    expect(result.total).toBe(1);
    expect(result.items[0]?.nickname).toBe("设备用户");
  });

  it("用户列表拼接关键字与角色筛选", () => {
    expect(buildUsersPath({ keyword: "dev", role: "admin", limit: 20, offset: 40 })).toBe(
      "/admin/users?keyword=dev&role=admin&limit=20&offset=40",
    );
  });

  it("钱包流水拼接用户、类型与日期筛选", () => {
    expect(
      buildWalletPath({
        userId: 3,
        type: "consume",
        from: "2026-11-01",
        to: "2026-11-02",
        limit: 20,
        offset: 0,
      }),
    ).toBe("/admin/wallet?user_id=3&type=consume&from=2026-11-01&to=2026-11-02&limit=20&offset=0");
  });

  it("用量筛选参数拼接", () => {
    expect(
      buildUsagePath({
        userId: 3,
        modality: "image",
        from: "2026-11-01",
        to: "2026-11-02",
        limit: 50,
        offset: 0,
      }),
    ).toBe("/admin/usage?user_id=3&modality=image&from=2026-11-01&to=2026-11-02&limit=50&offset=0");
  });

  it("价格列表走 GET /admin/prices 并解包 prices", async () => {
    mockedRequest.mockResolvedValueOnce({
      prices: [{ id: 1, kind: "outline", unit: "page", unit_price: 2, active: true }],
    });

    const result = await fetchPrices();

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/prices",
      method: "get",
    });
    expect(result[0]?.kind).toBe("outline");
    expect(result[0]?.unit_price).toBe(2);
  });

  it("保存价格走 POST /admin/prices", async () => {
    mockedRequest.mockResolvedValueOnce({
      id: 1,
      kind: "outline",
      unit: "page",
      unit_price: 3,
      active: false,
    });

    await savePrice({ kind: "outline", unit: "page", unit_price: 3, active: false });

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/prices",
      method: "post",
      data: { kind: "outline", unit: "page", unit_price: 3, active: false },
    });
  });

  it("画风列表走 GET /admin/styles 并解包 styles", async () => {
    mockedRequest.mockResolvedValueOnce({
      styles: [{ id: "guofeng", name: "国风", prompt: "水墨画", active: true, sort: 0 }],
    });

    const result = await fetchStyles();

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/styles",
      method: "get",
    });
    expect(result[0]?.name).toBe("国风");
    expect(result[0]?.active).toBe(true);
  });

  it("保存画风走 POST /admin/styles 并携带完整载荷", async () => {
    mockedRequest.mockResolvedValueOnce({
      id: "guofeng",
      name: "国风",
      prompt: "水墨画",
      active: false,
      sort: 2,
    });

    await createStyle({
      id: "guofeng",
      name: "国风",
      prompt: "水墨画",
      active: false,
      sort: 2,
    });

    expect(mockedRequest).toHaveBeenCalledWith({
      url: "/admin/styles",
      method: "post",
      data: {
        id: "guofeng",
        name: "国风",
        prompt: "水墨画",
        active: false,
        sort: 2,
      },
    });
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
