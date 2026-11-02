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
}

export type TaskState = 'pending' | 'running' | 'done' | 'failed'

export interface PageStatus {
  script: TaskState
  image: TaskState
  audio: TaskState
}

export interface BookPage {
  number: number
  character_id: string
  animal_cn: string
  animal_en: string
  visual_description: string
  image_prompt: string
  transcript_cn: string
  transcript_en: string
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
  created_at: string
}

export interface Book {
  schema_version: number
  meta: BookMeta
  style: Record<string, unknown>
  characters: BookCharacter[]
  pages: BookPage[]
}

export interface ProjectSummary extends BookMeta {
  path: string
}

export interface Character {
  id: string
  name_cn: string
  name_en: string
  voice_file: string
  voice_id: string
  /** 参考图相对路径列表，例如 `ref/reference.png`；空表示未上传。 */
  ref_images?: string[]
  /** 兼容旧后端的单图字段。 */
  ref_image?: string
  created_at: string
  updated_at: string
}

export interface CharacterCreatePayload {
  id?: string
  name_cn: string
  name_en: string
}

export interface TemplateInfo {
  id: string
  name: string
  version: number
  sha256: string
  page_template: string
  cover_templates: string[]
  style_id: string
  path: string
  style?: Record<string, unknown>
}

export interface AppSettings {
  cloud_base_url: string
  concurrency: number
  default_template: string
  data_dir: string
  cloud_logged_in: boolean
  session_user: Record<string, unknown> | null
}

export interface ExportResult {
  path: string
  pages: number
}

export interface ProjectCreatePayload {
  title_cn: string
  title_en?: string
  page_count: number
  template_id: string
  template_version?: number
  style_id?: string
  characters?: BookCharacter[]
}

export interface PageUpdatePayload {
  character_id?: string
  animal_cn?: string
  animal_en?: string
  visual_description?: string
  image_prompt?: string
  transcript_cn?: string
  transcript_en?: string
  image?: string
  audio?: string
  status?: Partial<PageStatus>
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
}

export interface OutlinePayload {
  theme: string
  page_count: number
  character_ids?: string[]
  /** 与 book.json 的 style 对象一致；兼容旧的 style_id 字符串。 */
  style?: string | Record<string, unknown>
}

export interface GeneratePagesPayload {
  numbers?: number[]
}

export interface GenerationAccepted {
  job_id: string
}
