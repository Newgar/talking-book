/**
 * 后台管理端数据模型
 *
 * 与 server/app/routers/admin.py 的返回结构保持一致。
 */

export interface AdminUser {
  id: number;
  nickname: string;
  label?: string | null;
  role: string;
  points_balance: number;
  balance?: number;
  newapi_token_id?: number | null;
  device_id?: string | null;
  device_id_masked?: string | null;
  is_disabled?: boolean;
  usage_total_points?: number;
  usage_total_calls?: number;
  created_at?: string | null;
}

export interface WalletTxn {
  id: number;
  user_id: number;
  type: string;
  amount_points: number;
  points_after: number;
  note?: string | null;
  ref_task_id?: string | null;
  created_at?: string | null;
}

export interface UsageEntry {
  id: number;
  user_id: number;
  task_id?: string | null;
  modality: string;
  model?: string | null;
  qty: number;
  points: number;
  points_after?: number | null;
  upstream_quota?: number | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  request_id?: string | null;
  created_at?: string | null;
}

export interface UsageStat {
  date: string;
  modality: string;
  calls: number;
  points: number;
  prompt_tokens: number;
  completion_tokens: number;
  upstream_quota?: number | null;
}

export interface TemplateMeta {
  id: string;
  name: string;
  version: number;
  sha256?: string | null;
  kind?: string | null;
  active?: boolean | null;
}

export interface PriceConfig {
  id?: number;
  kind: string;
  unit: string;
  unit_price: number;
  active: boolean;
}

export interface PriceInput {
  kind: string;
  unit: string;
  unit_price: number;
  active: boolean;
}

export interface ArtStyle {
  id: string;
  name: string;
  prompt: string;
  active: boolean;
  sort: number;
}

export interface ArtStyleInput {
  id?: string;
  name: string;
  prompt: string;
  active: boolean;
  sort?: number;
}

export interface Paged<T> {
  items: T[];
  total: number;
}
