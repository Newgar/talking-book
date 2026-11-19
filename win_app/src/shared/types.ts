/** 主进程、preload 与渲染层共用的类型定义。 */

export type SidecarMode = 'dev' | 'prod'

export interface SidecarMeta {
  version: string
  mode: SidecarMode
  localBaseUrl: string
  /** 本地 API 的 X-Local-Token；主进程在窗口创建前注入。 */
  token: string
  /** 本地服务启动失败时的中文提示。 */
  error?: string
}

export interface LocalBridge {
  get<T = unknown>(path: string): Promise<T>
  post<T = unknown>(path: string, body?: unknown): Promise<T>
  put<T = unknown>(path: string, body?: unknown): Promise<T>
  del<T = unknown>(path: string, body?: unknown): Promise<T>
}

export interface TaskProgress {
  taskId: string
  status: 'pending' | 'running' | 'done' | 'failed'
  progress: number
  message?: string
}

export interface ApiBridge {
  local: LocalBridge
  meta: SidecarMeta
  onProgress?: (callback: (progress: TaskProgress) => void) => void
  /** 在系统文件管理器中定位导出文件；浏览器预览环境不提供。 */
  showItemInFolder?: (path: string) => Promise<{ ok: boolean; error?: string }>
}

export type TaskState = 'pending' | 'running' | 'done' | 'failed'

export interface PageStatus {
  script: TaskState
  image: TaskState
  audio: TaskState
}

/** book.json v3 单页：一页最多引用 4 个角色。 */
export interface BookPage {
  number: number
  character_ids: string[]
  word_cn: string
  word_en: string
  visual_description: string
  image_prompt: string
  transcript_cn: string
  image: string
  audio: string
  status: PageStatus
}

export interface BookCharacter {
  id: string
  name_cn: string
  name_en: string
}

export interface BookMeta {
  id: string
  title_cn: string
  title_en: string
  page_count: number
  template_id: string
  template_version: number
  style_id: string
  /** book.json v3 的插画风格。 */
  art_style: ArtStyle
  created_at: string
  /** 故事主题；后端在大纲生成成功后写入，旧书可能没有，读取时以标题回填。 */
  theme?: string
}

/** book.json v4 封面：标题仍保存在 meta.title_cn/title_en。 */
export interface BookCover {
  character_ids: string[]
  visual_description: string
  image_prompt: string
  image: string
  status: { image: 'pending' | 'running' | 'done' | 'failed' }
}

export interface Book {
  schema_version: number
  meta: BookMeta
  style: Record<string, unknown>
  characters: BookCharacter[]
  cover: BookCover
  pages: BookPage[]
}

export interface ProjectSummary extends BookMeta {
  path: string
}

export type CharacterOrigin = 'original' | 'existing'
export type CharacterSpecies =
  | 'human'
  | 'humanoid_animal'
  | 'animal'
  | 'fantasy'
  | 'other'
export type CharacterGender = 'female' | 'male' | 'neutral' | 'unspecified'
export type CharacterAge =
  | 'child'
  | 'teen'
  | 'young_adult'
  | 'middle_aged'
  | 'elderly'
  | 'unspecified'

/** 角色的结构化资料：生图与音色共用。 */
export interface CharacterProfile {
  name_cn: string
  species_type: CharacterSpecies
  species_name: string
  gender: CharacterGender
  age_group: CharacterAge
  /** 性格 / 特点，只负责叙事与表演。 */
  personality: string
  /** 体型、发型/毛色、服装、配饰、主色。 */
  appearance: string
  /** 音调、语速、口音、情感；留空则自动推断。 */
  voice_style?: string | null
}

export interface Character extends CharacterProfile {
  id: string
  name_en: string
  /** original（原创）或 existing（已有角色）。 */
  origin_type?: CharacterOrigin
  /** 画风 id；已有角色可能为空。 */
  art_style?: string | null
  /** 头像相对路径，例如 `avatar.png`。 */
  avatar?: string
  voice_file: string
  voice_id: string
  /** 声音设计得到的音色描述。 */
  voice_prompt?: string | null
  /** 试音音频相对路径，例如 `voice/preview.wav`。 */
  voice_preview?: string | null
  /** 最近一次试音使用的 seed。 */
  voice_seed?: number | null
  /** 参考图相对路径列表，例如 `ref/reference.png`；空表示未上传。 */
  ref_images?: string[]
  /** 兼容旧后端的单图字段。 */
  ref_image?: string
  created_at: string
  updated_at: string
}

export interface CharacterCreatePayload extends CharacterProfile {
  id?: string
  name_en?: string
  origin_type?: CharacterOrigin
  art_style?: string | null
  ref_images?: string[]
  draft_image?: string | null
  voice_id?: string | null
  voice_prompt?: string | null
  voice_preview?: string | null
  voice_seed?: number | null
}

/** 编辑角色时后端只接受这些字段。 */
export interface CharacterUpdatePayload extends Partial<CharacterProfile> {
  name_en?: string
  art_style?: string | null
  ref_images?: string[]
  draft_image?: string | null
}

export interface CharacterPreviewPayload extends CharacterProfile {
  origin_type: CharacterOrigin
  art_style?: string | null
  /** 已上传到 characters/_drafts 的临时参考图路径。 */
  ref_image_path?: string
}

/** `POST /characters/preview` 的返回：同步生成一张草稿图。 */
export interface CharacterPreviewResult {
  draft_id: string
  /** 例如 `characters/_drafts/<id>.png`。 */
  image: string
}

/** 第 3 步音色预览请求（win_py 转发到云端）。 */
export interface VoicePreviewPayload {
  character: CharacterProfile
  ref_audio_b64?: string
}

/** 第 3 步音色预览返回：音色句柄 + 试音草稿。 */
export interface VoicePreviewResult {
  voice_key: string
  voice_prompt: string | null
  preview_text: string
  seed: number | null
  charged_points?: number
  /** 例如 `characters/_drafts/voice/<id>.wav`。 */
  audio_path: string
  draft_id: string
}

/** `GET /styles` 的画风条目。 */
export interface ArtStyle {
  id: string
  name: string
  prompt?: string
  description?: string
}

export interface TemplateInfo {
  id: string
  name: string
  version: number
  sha256: string
  page_template: string
  cover_templates: string[]
  style_id: string
  style?: Record<string, unknown>
}

export interface AppSettings {
  cloud_base_url: string
  concurrency: number
  default_template: string
  data_dir: string
  /** 脱敏后的硬件码，本地账户按它自动开户。 */
  device_id_masked?: string
  /** 本机是否已绑定云端账户。 */
  registered?: boolean
  /** 云端返回的积分余额；云端不可达时可能缺失。 */
  points_balance?: number | null
}

/** `GET /system/info`：桌面端据此区分云端多用户与单用户本地模式。 */
export interface SystemInfo {
  mode: 'cloud' | 'local'
  version?: string
  capabilities: {
    account: boolean
    billing: boolean
    model_config: boolean
    cloud_settings: boolean
  }
}

/** 单用户本地模式的模型配置（`GET/PUT /model-settings`）。 */
export interface ModelSettings {
  chat: { base_url: string; model: string; timeout: number; has_key: boolean; api_key?: string }
  image: {
    base_url: string
    model: string
    size: string
    timeout: number
    has_key: boolean
    api_key?: string
  }
  tts: {
    provider: string
    base_url: string
    model: string
    voice: string
    has_key: boolean
    api_key?: string
  }
  concurrency: number
}

/** `PUT /model-settings`：只提交需要修改的字段，空 api_key 表示不修改。 */
export interface ModelSettingsUpdate {
  chat?: { base_url?: string; model?: string; timeout?: number; api_key?: string }
  image?: {
    base_url?: string
    model?: string
    size?: string
    timeout?: number
    api_key?: string
  }
  tts?: {
    provider?: string
    base_url?: string
    model?: string
    voice?: string
    api_key?: string
  }
  concurrency?: number
}

/** `POST /model-settings/test` 的返回。 */
export interface ModelSettingsTestResult {
  ok: boolean
  message: string
}

/** `POST /model-settings/test` 支持的模型类型。 */
export type ModelSettingsKind = 'chat' | 'image' | 'tts'

/** 云端用量统计，对应 win_py `GET /account` 的 `usage` 字段。 */
export interface AccountUsageSummary {
  today_points?: number
  total_points?: number
  today_calls?: number
  total_calls?: number
}

/** 单条 AI 用量记录（`recent_usage` / `GET /account/usage`）。 */
export interface AccountUsageItem {
  id?: number
  /** text / image / audio / voice。 */
  type?: string
  type_label?: string
  modality?: string
  model?: string
  qty?: number
  points?: number
  points_after?: number | null
  created_at?: string
}

/** 本机账户信息，对应 win_py `GET /account`。 */
export interface AccountInfo {
  id: number | string | null
  nickname: string
  points_balance: number | null
  device_id_masked: string
  usage: AccountUsageSummary
  recent_usage: AccountUsageItem[]
}

/** `GET /account/usage` 的分页结果。 */
export interface AccountUsagePage {
  total: number
  items: AccountUsageItem[]
}

/** 钱包流水条目（`GET /account/ledger`）。 */
export interface WalletLedgerItem {
  id?: number
  type?: string
  amount_points?: number
  points_after?: number | null
  note?: string | null
  ref_task_id?: string | null
  created_at?: string
}

/** `GET /account/ledger` 的分页结果。 */
export interface AccountLedgerPage {
  total: number
  points_balance: number | null
  items: WalletLedgerItem[]
}

/** `POST /account/refresh` 的返回。 */
export interface AccountRefreshResult {
  ok?: boolean
  registered: boolean
  device_id_masked?: string
  points_balance?: number | null
  error?: string
}

export interface ExportResult {
  path: string
  pages: number
}

export interface ProjectCreatePayload {
  /** 新建向导不再填写标题；标题由大纲生成后写入。 */
  title_cn?: string
  title_en?: string
  /** 故事主题：创建项目时写入，供大纲生成使用。 */
  theme?: string
  page_count: number
  template_id: string
  template_version?: number
  style_id?: string
  art_style?: ArtStyle
  characters?: BookCharacter[]
}

/** `PUT /projects/{id}/cover`：只提交需要修改的字段。 */
export interface CoverUpdatePayload {
  title_cn?: string
  title_en?: string
  character_ids?: string[]
  visual_description?: string
  image_prompt?: string
  image?: string
  status?: Record<string, unknown>
}

/** book.json v3 页面的可编辑字段。 */
export interface PageUpdatePayload {
  character_ids?: string[]
  word_cn?: string
  word_en?: string
  visual_description?: string
  image_prompt?: string
  transcript_cn?: string
  image?: string
  audio?: string
  status?: Partial<PageStatus>
}

/** `POST /projects/{id}/pages/{n}/regenerate`：AI 重写整页内容。 */
export interface PageRegeneratePayload {
  mode: 'specified' | 'random'
  word_cn?: string
}

/** `POST /projects/{id}/pages/{n}/visual`：重画插图的画面准备。 */
export interface PageVisualPayload {
  visual_description?: string
}

/** 生成任务状态，与 win_py `GET /jobs/{id}` 保持一致。 */
export type JobStatus = 'pending' | 'running' | 'done' | 'failed' | 'cancelled'

export interface GenerationJob {
  id: string
  /** outline / image / audio 等。 */
  kind: string
  status: JobStatus
  progress: number
  message?: string
  /** win_py 返回页码数组；兼容返回数量的实现。 */
  pages_done: number | number[]
  pages_failed: number | number[]
  /** 本次任务需要处理的页数；旧版后端可能缺失。 */
  total?: number
}

export interface OutlinePayload {
  theme: string
  page_count: number
  character_ids?: string[]
  /** 与 book.json 的 style 对象一致；兼容旧的 style_id 字符串。 */
  style?: string | Record<string, unknown>
}

/** `POST /projects/{id}/generate/images|audio` 的请求体。 */
export interface GeneratePagesPayload {
  numbers?: number[]
  /** 生图时是否同时生成封面。 */
  include_cover?: boolean
}

/** 生成接口参数别名，与 `GeneratePagesPayload` 保持一致。 */
export type GenerationRequest = GeneratePagesPayload

export interface GenerationAccepted {
  job_id: string
}
