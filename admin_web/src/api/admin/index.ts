import request from "@/utils/request";
import type {
  AdminUser,
  ArtStyle,
  ArtStyleInput,
  Paged,
  PriceConfig,
  PriceInput,
  SystemSettings,
  SystemSettingsInput,
  TemplateMeta,
  UsageEntry,
  UsagePage,
  UsageStat,
  UsageSummary,
  WalletTxn,
} from "./types";

/**
 * 后端列表接口可能直接返回数组，也可能包在 `items` / `users` / `ledger` 里。
 */
export function asList<T>(data: unknown, key = "items"): T[] {
  if (Array.isArray(data)) return data as T[];

  if (data && typeof data === "object") {
    const record = data as Record<string, unknown>;
    const candidate =
      record[key] ??
      record.items ??
      record.list ??
      record.users ??
      record.templates ??
      record.prices ??
      record.ledger ??
      record.usage;
    if (Array.isArray(candidate)) return candidate as T[];

    // 兼容其他字段名：返回对象里第一个数组值
    for (const value of Object.values(record)) {
      if (Array.isArray(value)) return value as T[];
    }
  }
  return [];
}

function toPaged<T>(data: unknown, key: string): Paged<T> {
  const items = asList<T>(data, key);
  const record = data && typeof data === "object" ? (data as Record<string, unknown>) : null;
  const total = typeof record?.total === "number" ? record.total : items.length;
  return { items, total };
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  });
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** 登录：POST /admin/login */
export function login(payload: { username: string; password: string }) {
  return request<{ token: string; token_type?: string; user?: AdminUser | null }>({
    url: "/admin/login",
    method: "post",
    data: payload,
  });
}

export interface UsersQuery {
  keyword?: string;
  role?: string;
  limit?: number;
  offset?: number;
}

export function buildUsersPath(query: UsersQuery = {}): string {
  return `/admin/users${buildQuery({
    keyword: query.keyword,
    role: query.role,
    limit: query.limit ?? 50,
    offset: query.offset ?? 0,
  })}`;
}

/** 用户列表：GET /admin/users */
export function fetchUsers(query: UsersQuery = {}): Promise<Paged<AdminUser>> {
  return request<unknown>({ url: buildUsersPath(query), method: "get" }).then((data) =>
    toPaged<AdminUser>(data, "users"),
  );
}

/** 调整积分（正负均可）：POST /admin/users/{id}/points */
export function adjustUserPoints(
  userId: number,
  amount: number,
  note: string,
): Promise<unknown> {
  return request({
    url: `/admin/users/${userId}/points`,
    method: "post",
    data: { amount, note },
  });
}

export interface WalletQuery {
  userId?: number | null;
  type?: string;
  from?: string;
  to?: string;
  limit?: number;
  offset?: number;
}

export function buildWalletPath(query: WalletQuery = {}): string {
  return `/admin/wallet${buildQuery({
    user_id: query.userId,
    type: query.type,
    from: query.from,
    to: query.to,
    limit: query.limit ?? 50,
    offset: query.offset ?? 0,
  })}`;
}

/** 钱包流水：GET /admin/wallet */
export function fetchWallet(query: WalletQuery = {}): Promise<Paged<WalletTxn>> {
  return request<unknown>({ url: buildWalletPath(query), method: "get" }).then((data) =>
    toPaged<WalletTxn>(data, "items"),
  );
}

export interface UsageQuery {
  userId?: number | null;
  modality?: string;
  type?: string;
  from?: string;
  to?: string;
  limit?: number;
  offset?: number;
}

export function buildUsagePath(query: UsageQuery = {}): string {
  return `/admin/usage${buildQuery({
    user_id: query.userId,
    modality: query.modality,
    type: query.type,
    from: query.from,
    to: query.to,
    limit: query.limit ?? 50,
    offset: query.offset ?? 0,
  })}`;
}

const EMPTY_USAGE_SUMMARY: UsageSummary = {
  calls: 0,
  points: 0,
  cost_yuan: 0,
  cost_points: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
};

function toUsageSummary(data: unknown): UsageSummary {
  const record =
    data && typeof data === "object" ? (data as Record<string, unknown>) : null;
  const raw =
    record?.summary && typeof record.summary === "object"
      ? (record.summary as Record<string, unknown>)
      : null;
  if (!raw) return { ...EMPTY_USAGE_SUMMARY };

  const pickNumber = (value: unknown): number => {
    const number = Number(value);
    return Number.isFinite(number) ? number : 0;
  };

  return {
    calls: pickNumber(raw.calls),
    points: pickNumber(raw.points),
    cost_yuan: pickNumber(raw.cost_yuan),
    cost_points: pickNumber(raw.cost_points),
    prompt_tokens: pickNumber(raw.prompt_tokens),
    completion_tokens: pickNumber(raw.completion_tokens),
  };
}

/** 用量明细：GET /admin/usage */
export function fetchUsage(query: UsageQuery = {}): Promise<UsagePage> {
  return request<unknown>({ url: buildUsagePath(query), method: "get" }).then(
    (data) => {
      const paged = toPaged<UsageEntry>(data, "items");
      return { ...paged, summary: toUsageSummary(data) };
    },
  );
}

/** 按天/模态聚合统计：GET /admin/usage/stats */
export function fetchUsageStats(days = 7): Promise<UsageStat[]> {
  return request<unknown>({
    url: `/admin/usage/stats${buildQuery({ days })}`,
    method: "get",
  }).then((data) => asList<UsageStat>(data, "items"));
}

/** 模板列表：GET /admin/templates */
export function fetchTemplates(): Promise<TemplateMeta[]> {
  return request<unknown>({ url: "/admin/templates", method: "get" }).then((data) =>
    asList<TemplateMeta>(data, "templates"),
  );
}

/** 价目表：GET /admin/prices */
export function fetchPrices(): Promise<PriceConfig[]> {
  return request<unknown>({ url: "/admin/prices", method: "get" }).then((data) =>
    asList<PriceConfig>(data, "prices"),
  );
}

/** 新增或更新价格（按 kind upsert）：POST /admin/prices */
export function savePrice(payload: PriceInput): Promise<PriceConfig> {
  return request<PriceConfig>({
    url: "/admin/prices",
    method: "post",
    data: payload,
  });
}

/** 系统设置：GET /admin/settings */
export function fetchSettings(): Promise<SystemSettings> {
  return request<{ settings: SystemSettings }>({
    url: "/admin/settings",
    method: "get",
  }).then((data) => data.settings);
}

/** 保存系统设置：PUT /admin/settings（只提交变化的字段） */
export function saveSettings(
  payload: SystemSettingsInput,
): Promise<SystemSettings> {
  return request<{ settings: SystemSettings }>({
    url: "/admin/settings",
    method: "put",
    data: payload,
  }).then((data) => data.settings);
}

/** 画风列表：GET /admin/styles */
export function fetchStyles(): Promise<ArtStyle[]> {
  return request<unknown>({ url: "/admin/styles", method: "get" }).then((data) =>
    asList<ArtStyle>(data, "styles"),
  );
}

/** 新增或更新画风（按 id upsert，id 缺省由服务端按名称生成）：POST /admin/styles */
export function createStyle(payload: ArtStyleInput): Promise<ArtStyle> {
  return request<ArtStyle>({
    url: "/admin/styles",
    method: "post",
    data: payload,
  });
}

/** 删除画风：DELETE /admin/styles/{id} */
export function deleteStyle(id: string): Promise<unknown> {
  return request({
    url: `/admin/styles/${encodeURIComponent(id)}`,
    method: "delete",
  });
}
