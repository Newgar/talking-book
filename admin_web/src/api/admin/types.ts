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
  /** 16 位用户 UUID，格式 xxxx-xxxx-xxxx-xxxx，用作 new-api 令牌名称 */
  user_id?: string;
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
  type?: string;
  type_label?: string;
  model?: string | null;
  qty: number;
  unit?: string | null;
  points: number;
  points_after?: number | null;
  price_yuan?: number | null;
  ratio_snapshot?: number | null;
  cost_yuan?: number | null;
  cost_points?: number | null;
  margin_points?: number | null;
  margin_yuan?: number | null;
  upstream_quota?: number | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  request_id?: string | null;
  created_at?: string | null;
}

/** 当前筛选条件下的用量汇总，不受分页影响。 */
export interface UsageSummary {
  calls: number;
  points: number;
  cost_yuan: number;
  cost_points: number;
  prompt_tokens: number;
  completion_tokens: number;
}

export interface UsagePage extends Paged<UsageEntry> {
  summary: UsageSummary;
}

export interface UsageStat {
  date: string;
  modality: string;
  type?: string;
  type_label?: string;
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
  unit_price_yuan: number;
  active: boolean;
}

export interface PriceInput {
  kind: string;
  unit: string;
  unit_price_yuan: number;
  active: boolean;
}

/** 系统设置：定价与语音服务的全局参数。 */
export interface SystemSettings {
  points_per_yuan: number;
  audio_cost_yuan_per_second: number;
  audio_concurrency: number;
  audio_min_seconds: number;
  image_concurrency: number;
  voice_create_cost_yuan: number;
  bailian_tts_input_yuan_per_mtoken: number;
  bailian_tts_output_yuan_per_mtoken: number;
  tts_provider: string;
  doubao_api_key_configured: boolean;
  bailian_api_key_configured: boolean;
  bailian_workspace_id: string;
  bailian_region: string;
  /** 文本模型名（用于大纲与提示词），空串表示未配置 */
  text_model: string;
  /** 图片模型名（用于生图），空串表示未配置 */
  image_model: string;
  /** new-api 地址（非密钥）：模型校验、建用户令牌、查日志共用，保存后立即生效 */
  newapi_base_url: string;
  /** 是否已配置 new-api 访问令牌（只读） */
  newapi_admin_token_configured: boolean;
  /** new-api 管理员数字 ID，默认 1 */
  newapi_admin_user_id: number;
  /** 只写不读：留空表示不修改，提交空串表示清除 */
  doubao_api_key?: string;
  bailian_api_key?: string;
  /** 只写不读：与 doubao/bailian 密钥同规则，留空不修改、空串清除 */
  newapi_admin_token?: string;
}

export type SystemSettingsInput = Partial<SystemSettings>;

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
