import type {
  AccountInfo,
  AccountLedgerPage,
  AccountRefreshResult,
  AccountUsageItem,
  AccountUsagePage,
  ApiBridge,
  AppSettings,
  ArtStyle,
  Book,
  BookPage,
  Character,
  CharacterCreatePayload,
  CharacterPreviewPayload,
  CharacterPreviewResult,
  CharacterUpdatePayload,
  CoverUpdatePayload,
  ExportResult,
  GeneratePagesPayload,
  GenerationAccepted,
  GenerationJob,
  ModelSettings,
  ModelSettingsKind,
  ModelSettingsTestResult,
  ModelSettingsUpdate,
  OutlinePayload,
  PageRegeneratePayload,
  PageUpdatePayload,
  PageVisualPayload,
  ProjectCreatePayload,
  ProjectSummary,
  SystemInfo,
  TaskProgress,
  TemplateInfo,
  VoicePreviewPayload,
  VoicePreviewResult,
  WalletLedgerItem
} from '../../shared/types'

const DEFAULT_LOCAL_BASE_URL = 'http://127.0.0.1:8765'

export class LocalApiError extends Error {
  readonly status: number

  constructor(message: string, status = 0) {
    super(message)
    this.name = 'LocalApiError'
    this.status = status
  }
}

function bridge(): ApiBridge | undefined {
  return typeof window === 'undefined' ? undefined : window.api
}

/** 优先取 preload 注入的 token，兜底取调试用全局变量。 */
export function resolveLocalToken(): string {
  const fromBridge = bridge()?.meta?.token
  if (fromBridge) return fromBridge
  if (typeof window !== 'undefined' && window.__LOCAL_TOKEN__) {
    return window.__LOCAL_TOKEN__
  }
  return ''
}

/** 优先取 preload 注入的地址（生产环境是随机端口），兜底 8765。 */
export function resolveLocalBaseUrl(): string {
  const fromBridge = bridge()?.meta?.localBaseUrl
  const injected = typeof window !== 'undefined' ? window.__LOCAL_BASE_URL__ : undefined
  const raw = fromBridge || injected || DEFAULT_LOCAL_BASE_URL
  return raw.replace(/\/+$/, '')
}

function extractDetail(data: unknown, status: number): string {
  if (data && typeof data === 'object') {
    const detail = (data as { detail?: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String((item as { msg?: unknown }).msg ?? '')
          }
          return ''
        })
        .filter(Boolean)
      if (parts.length) return `请求参数不合法：${parts.join('；')}`
    }
    const message = (data as { message?: unknown }).message
    if (typeof message === 'string' && message.trim()) return message
  }
  if (status === 401) return '本地访问令牌无效或缺失，请重启应用'
  if (status === 403) return '没有权限执行该操作'
  if (status === 404) return '请求的本地资源不存在'
  if (status === 409) return '数据冲突，请刷新后重试'
  if (status === 413) return '文件体积超过限制'
  if (status === 422) return '请求参数不合法'
  if (status >= 500) return `本地服务内部错误（HTTP ${status}）`
  return `本地请求失败（HTTP ${status}）`
}

async function parseResponse<T>(response: Response): Promise<T> {
  const raw = await response.text()
  let data: unknown = null
  if (raw) {
    try {
      data = JSON.parse(raw)
    } catch {
      if (response.ok) {
        throw new LocalApiError('本地服务返回了无法解析的数据', response.status)
      }
    }
  }

  if (!response.ok) {
    throw new LocalApiError(extractDetail(data, response.status), response.status)
  }
  return data as T
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const baseUrl = resolveLocalBaseUrl()
  const token = resolveLocalToken()
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers['X-Local-Token'] = token
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    })
  } catch {
    // 极端情况下（CORS 注入失败/代理拦截）回落到 preload 白名单，保证不白屏。
    if (hasBridge()) {
      return viaBridge<T>(method, path, body)
    }
    throw new LocalApiError(
      `无法连接本地服务（${baseUrl}），请确认本地服务已启动后重试`
    )
  }

  return parseResponse<T>(response)
}

/**
 * multipart 上传：交给浏览器设置 Content-Type（含 boundary），
 * 手动补 Content-Type 会让后端解析不到 file 字段。
 */
async function upload<T>(path: string, form: FormData): Promise<T> {
  const baseUrl = resolveLocalBaseUrl()
  const token = resolveLocalToken()
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers['X-Local-Token'] = token

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, { method: 'POST', headers, body: form })
  } catch {
    throw new LocalApiError(
      `无法连接本地服务（${baseUrl}），请确认本地服务已启动后重试`
    )
  }

  return parseResponse<T>(response)
}

function hasBridge(): boolean {
  return Boolean(bridge()?.local)
}

async function viaBridge<T>(method: string, path: string, body?: unknown): Promise<T> {
  const bridgeApi = bridge()
  if (!bridgeApi?.local) {
    throw new LocalApiError(
      `无法连接本地服务（${resolveLocalBaseUrl()}），请确认本地服务已启动后重试`
    )
  }
  try {
    switch (method) {
      case 'GET':
        return await bridgeApi.local.get<T>(path)
      case 'POST':
        return await bridgeApi.local.post<T>(path, body)
      case 'PUT':
        return await bridgeApi.local.put<T>(path, body)
      case 'DELETE':
        return await bridgeApi.local.del<T>(path, body)
      default:
        throw new LocalApiError(`不支持的请求方法：${method}`)
    }
  } catch (error) {
    if (error instanceof LocalApiError) throw error
    throw new LocalApiError(
      error instanceof Error ? error.message : '本地请求失败，请稍后重试'
    )
  }
}

/** 所有请求都会自动带上 X-Local-Token。 */
export const local = {
  get: <T = unknown>(path: string) => request<T>('GET', path),
  post: <T = unknown>(path: string, body?: unknown) => request<T>('POST', path, body),
  put: <T = unknown>(path: string, body?: unknown) => request<T>('PUT', path, body),
  del: <T = unknown>(path: string, body?: unknown) => request<T>('DELETE', path, body)
}

function id(value: string): string {
  return encodeURIComponent(value)
}

export const projectsApi = {
  list: () => local.get<ProjectSummary[]>('/projects'),
  get: (projectId: string) => local.get<Book>(`/projects/${id(projectId)}`),
  create: (payload: ProjectCreatePayload) => local.post<Book>('/projects', payload),
  update: (projectId: string, payload: Partial<ProjectCreatePayload>) =>
    local.put<Book>(`/projects/${id(projectId)}`, payload),
  remove: (projectId: string) => local.del<{ ok: boolean }>(`/projects/${id(projectId)}`),
  updatePage: (projectId: string, number: number, payload: PageUpdatePayload) =>
    local.put<BookPage>(`/projects/${id(projectId)}/pages/${number}`, payload),
  /** AI 按指定/随机内容重写整页；后端会清空旧插图与音频。 */
  regeneratePage: (projectId: string, number: number, payload: PageRegeneratePayload) =>
    local.post<BookPage>(`/projects/${id(projectId)}/pages/${number}/regenerate`, payload),
  /** 只让 AI 重写本页的 image_prompt，不改其它字段。 */
  regeneratePrompt: (projectId: string, number: number) =>
    local.post<BookPage>(`/projects/${id(projectId)}/pages/${number}/prompt`),
  /** 重画插图前准备画面：空 body 让 AI 重写描述与提示词，带描述则据此重写提示词。 */
  regenerateVisual: (projectId: string, number: number, payload?: PageVisualPayload) =>
    local.post<BookPage>(
      `/projects/${id(projectId)}/pages/${number}/visual`,
      payload ?? {}
    ),
  /** 保存封面字段；标题会同步写回 meta。 */
  updateCover: (projectId: string, payload: CoverUpdatePayload) =>
    local.put<Book>(`/projects/${id(projectId)}/cover`, payload),
  /** 根据封面画面描述重新生成 image_prompt。 */
  regenerateCoverPrompt: (projectId: string) =>
    local.post<Book>(`/projects/${id(projectId)}/cover/prompt`),
  exportDocx: (projectId: string, templateId?: string) =>
    local.post<ExportResult>(`/projects/${id(projectId)}/export`, {
      template_id: templateId ?? null
    }),
  importV1: (projectId: string, content: unknown) =>
    local.post<Book>(`/projects/${id(projectId)}/import`, { content })
}

export const charactersApi = {
  list: () => local.get<Character[]>('/characters'),
  create: (payload: CharacterCreatePayload) => local.post<Character>('/characters', payload),
  update: (characterId: string, payload: CharacterUpdatePayload) =>
    local.put<Character>(`/characters/${id(characterId)}`, payload),
  remove: (characterId: string) => local.del<{ ok: boolean }>(`/characters/${id(characterId)}`),
  uploadRef: (characterId: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return upload<Character>(`/characters/${id(characterId)}/ref`, form)
  },
  /** 新建角色的临时参考图：落到 characters/_drafts，保存时再复制进角色目录。 */
  uploadTempRef: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return upload<{ path: string; ref_image: string; image: string }>(
      '/characters/ref-temp',
      form
    )
  },
  /** 同步生成角色设计图草稿；后端最长等待 180 秒。 */
  preview: (payload: CharacterPreviewPayload) =>
    local.post<CharacterPreviewResult>('/characters/preview', payload),
  /** 第 3 步：生成音色与试音（win_py 转发到云端）。 */
  previewVoice: (payload: VoicePreviewPayload) =>
    local.post<VoicePreviewResult>('/characters/voice/preview', payload),
  /** 同音色重新合成试音（重抽）。 */
  rerollVoice: (voiceKey: string, seed?: number) =>
    local.post<VoicePreviewResult>('/characters/voice/reroll', {
      voice_key: voiceKey,
      ...(seed === undefined ? {} : { seed })
    })
}

export const stylesApi = {
  list: () => local.get<ArtStyle[]>('/styles')
}

export const generationApi = {
  outline: (projectId: string, payload: OutlinePayload) =>
    local.post<Book>(`/projects/${id(projectId)}/generate/outline`, payload),
  images: (
    projectId: string,
    numbers?: number[],
    options: { includeCover?: boolean } = {}
  ) => {
    const body: GeneratePagesPayload = {}
    if (numbers && numbers.length > 0) body.numbers = numbers
    if (options.includeCover) body.include_cover = true
    return local.post<GenerationAccepted>(
      `/projects/${id(projectId)}/generate/images`,
      body
    )
  },
  audio: (projectId: string, numbers?: number[]) =>
    local.post<GenerationAccepted>(
      `/projects/${id(projectId)}/generate/audio`,
      numbers && numbers.length > 0 ? { numbers } : {}
    ),
  job: (jobId: string) => local.get<GenerationJob>(`/jobs/${id(jobId)}`),
  /** 该项目仍在 pending/running 的任务，用于重新进入编辑器时恢复进度。 */
  projectJobs: (projectId: string) =>
    local.get<{ jobs: GenerationJob[] }>(`/projects/${id(projectId)}/jobs`)
}

export const templatesApi = {
  list: () => local.get<TemplateInfo[]>('/templates')
}

export const settingsApi = {
  get: () => local.get<AppSettings>('/settings'),
  update: (patch: Partial<Pick<AppSettings, 'cloud_base_url' | 'concurrency' | 'default_template'>>) =>
    local.put<AppSettings>('/settings', patch)
}

/**
 * 运行模式探测。云端 win_py 与单用户 standalone 都提供该接口；
 * 旧版 win_py 没有时由 AppModeContext 兜底为 cloud。
 */
export const systemApi = {
  info: () => local.get<SystemInfo>('/system/info')
}

function firstText(...values: unknown[]): string {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return ''
}

/** 兼容 `{ok,message}`、`{success,error}` 以及空响应等测试连接返回。 */
export function normalizeModelTestResult(raw: unknown): ModelSettingsTestResult {
  if (typeof raw === 'string' && raw.trim()) {
    return { ok: true, message: raw.trim() }
  }
  if (raw && typeof raw === 'object') {
    const data = raw as Record<string, unknown>
    const nested =
      data.data && typeof data.data === 'object'
        ? (data.data as Record<string, unknown>)
        : null
    const message = firstText(
      data.message,
      data.detail,
      data.error,
      nested?.message,
      nested?.detail,
      nested?.error
    )
    const nestedOk = nested && typeof nested.ok === 'boolean' ? nested.ok : undefined
    const okValue =
      typeof data.ok === 'boolean'
        ? data.ok
        : typeof data.success === 'boolean'
          ? data.success
          : nestedOk
    if (okValue !== undefined) {
      return { ok: okValue, message: message || (okValue ? '连接成功' : '连接失败') }
    }
    if (data.error) return { ok: false, message: message || '连接失败' }
    if (message) return { ok: true, message }
  }
  return { ok: true, message: '连接成功' }
}

/** 单用户本地模式的模型配置；云端模式由服务端管理员配置，不提供写接口。 */
export const modelSettingsApi = {
  get: () => local.get<ModelSettings>('/model-settings'),
  update: (payload: ModelSettingsUpdate) => local.put<ModelSettings>('/model-settings', payload),
  test: async (kind: ModelSettingsKind): Promise<ModelSettingsTestResult> => {
    const raw = await local.post<unknown>('/model-settings/test', { kind })
    return normalizeModelTestResult(raw)
  }
}

function toNumber(value: unknown, fallback = 0): number {
  const number = Number(value)
  return Number.isFinite(number) ? number : fallback
}

function normalizeUsageItem(raw: unknown): AccountUsageItem | null {
  if (!raw || typeof raw !== 'object') return null
  const item = raw as Record<string, unknown>
  return {
    id: typeof item.id === 'number' ? item.id : undefined,
    type: typeof item.type === 'string' ? item.type : '',
    type_label: typeof item.type_label === 'string' ? item.type_label : '',
    modality: typeof item.modality === 'string' ? item.modality : '',
    model: typeof item.model === 'string' ? item.model : '',
    qty: item.qty === undefined ? undefined : toNumber(item.qty),
    points: toNumber(item.points),
    points_after: typeof item.points_after === 'number' ? item.points_after : null,
    created_at: typeof item.created_at === 'string' ? item.created_at : ''
  }
}

function normalizeUsageList(raw: unknown): AccountUsageItem[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map(normalizeUsageItem)
    .filter((item): item is AccountUsageItem => item !== null)
}

function normalizeLedgerItem(raw: unknown): WalletLedgerItem | null {
  if (!raw || typeof raw !== 'object') return null
  const item = raw as Record<string, unknown>
  return {
    id: typeof item.id === 'number' ? item.id : undefined,
    type: typeof item.type === 'string' ? item.type : '',
    amount_points: toNumber(item.amount_points),
    points_after: typeof item.points_after === 'number' ? item.points_after : null,
    note: typeof item.note === 'string' ? item.note : null,
    ref_task_id: typeof item.ref_task_id === 'string' ? item.ref_task_id : null,
    created_at: typeof item.created_at === 'string' ? item.created_at : ''
  }
}

type RawPage = Record<string, unknown> | null

function usageItems(raw: RawPage): unknown {
  return raw?.items ?? raw?.usage
}

function ledgerItems(raw: RawPage): unknown {
  return raw?.items ?? raw?.ledger
}

/** 本机账户：硬件码自动开户后由 win_py 代理云端信息。 */
export const accountApi = {
  get: async (): Promise<AccountInfo> => {
    const raw = await local.get<Record<string, unknown>>('/account')
    const usage = (raw?.usage && typeof raw.usage === 'object' ? raw.usage : {}) as Record<
      string,
      unknown
    >
    const balance = raw?.points_balance
    return {
      id: typeof raw?.id === 'number' || typeof raw?.id === 'string' ? raw.id : null,
      nickname: typeof raw?.nickname === 'string' ? raw.nickname : '',
      points_balance: balance === null || balance === undefined ? null : toNumber(balance),
      device_id_masked: typeof raw?.device_id_masked === 'string' ? raw.device_id_masked : '',
      usage: {
        today_points: toNumber(usage.today_points),
        total_points: toNumber(usage.total_points),
        today_calls: toNumber(usage.today_calls),
        total_calls: toNumber(usage.total_calls)
      },
      recent_usage: normalizeUsageList(raw?.recent_usage)
    }
  },
  usage: async (limit = 50, offset = 0): Promise<AccountUsagePage> => {
    const raw = await local.get<RawPage>(
      `/account/usage?limit=${Math.max(1, limit)}&offset=${Math.max(0, offset)}`
    )
    return { total: toNumber(raw?.total), items: normalizeUsageList(usageItems(raw)) }
  },
  ledger: async (limit = 50): Promise<AccountLedgerPage> => {
    const raw = await local.get<RawPage>(`/account/ledger?limit=${Math.max(1, limit)}`)
    const balance = raw?.points_balance ?? raw?.balance
    const rows = ledgerItems(raw)
    return {
      total: toNumber(raw?.total),
      points_balance: balance === null || balance === undefined ? null : toNumber(balance),
      items: (Array.isArray(rows) ? rows : [])
        .map(normalizeLedgerItem)
        .filter((item): item is WalletLedgerItem => item !== null)
    }
  },
  refresh: async (): Promise<AccountRefreshResult> => {
    const raw = await local.post<Record<string, unknown>>('/account/refresh')
    const error = typeof raw?.error === 'string' ? raw.error.trim() : ''
    if (raw?.ok === false && error) {
      throw new LocalApiError(error, 502)
    }
    return {
      ok: raw?.ok !== false,
      registered: Boolean(raw?.registered),
      device_id_masked: typeof raw?.device_id_masked === 'string' ? raw.device_id_masked : '',
      points_balance:
        raw?.points_balance === null || raw?.points_balance === undefined
          ? null
          : toNumber(raw.points_balance)
    }
  }
}

export const tasksApi = {
  create: (type: string, payload: Record<string, unknown>) =>
    local.post<{ task_id: string; reserved: number }>('/tasks', { type, payload }),
  get: (taskId: string) =>
    local.get<{
      id: string
      status: TaskProgress['status']
      progress: number
      error?: string
    }>(`/tasks/${id(taskId)}`),
  cancel: (taskId: string) => local.post<{ id: string }>(`/tasks/${id(taskId)}/cancel`)
}

/** local-asset:// 由主进程注册，只允许读取 books/<projectId>/ 内的文件。 */
export function localAssetUrl(projectId: string, relativePath: string): string {
  const segments = safeSegments(relativePath)
  if (!segments.length) {
    return ''
  }
  return `local-asset://project/${id(projectId)}/${segments.map(id).join('/')}`
}

const CHARACTER_ID = /^[a-z0-9][a-z0-9-]{0,63}$/

function safeSegments(relativePath: string): string[] {
  const segments = (relativePath || '')
    .replace(/\\/g, '/')
    .split('/')
    .filter(Boolean)
  if (!segments.length || segments.some((segment) => segment === '.' || segment === '..')) {
    return []
  }
  return segments
}

/** 角色参考图：local-asset://character/<id>/<相对路径>，由主进程映射到 characters/<id>/。 */
export function characterAssetUrl(characterId: string, relativePath: string): string {
  if (!CHARACTER_ID.test(characterId)) return ''
  const segments = safeSegments(relativePath)
  if (!segments.length) return ''
  return `local-asset://character/${id(characterId)}/${segments.map(id).join('/')}`
}

/**
 * 角色草稿图（`characters/_drafts/x.png`）：主进程把 `character/_drafts/...`
 * 映射到 characters/_drafts/，仅用于预览生成结果，不参与导出。
 */
export function draftAssetUrl(draftImage?: string): string {
  const segments = safeSegments((draftImage || '').replace(/^characters\//, ''))
  const index = segments.indexOf('_drafts')
  if (index < 0) return ''
  const rest = segments.slice(index + 1)
  if (!rest.length) return ''
  return `local-asset://character/_drafts/${rest.map(id).join('/')}`
}

/**
 * 兼容后端给的几种路径写法：
 * - 完整 URL / data: / local-asset: 原样返回
 * - `characters/<id>/ref/x.png` → 去掉 characters 前缀
 * - `ref/x.png` / `x.png` → 相对角色目录
 */
export function characterRefUrl(characterId: string, refImage?: string): string {
  const raw = (refImage || '').trim()
  if (!raw) return ''
  if (/^(https?:|data:|blob:|local-asset:)/i.test(raw)) return raw
  let relative = raw.replace(/\\/g, '/').replace(/^\/+/, '')
  const prefix = `characters/${characterId}/`
  if (relative.toLowerCase().startsWith(prefix.toLowerCase())) {
    relative = relative.slice(prefix.length)
  }
  return characterAssetUrl(characterId, relative)
}

/** win_py 返回 ref_images 数组；兼容旧的单图 ref_image。 */
export function primaryRefImage(
  character: Pick<Character, 'ref_image' | 'ref_images'>
): string {
  if (character.ref_image) return character.ref_image
  return character.ref_images?.find((item) => item.trim()) || ''
}

/** 把任意异常转成可直接展示的中文。 */
export function toChineseError(error: unknown): string {
  if (error instanceof LocalApiError) return error.message
  if (error instanceof Error && /[\u4e00-\u9fa5]/.test(error.message)) {
    return error.message
  }
  return '操作失败，请稍后重试'
}

/** 本机尚未绑定账户时的统一提示。 */
export const ACCOUNT_UNBOUND_MESSAGE = '本机尚未绑定账户，请到账户页重试'

const ACCOUNT_UNBOUND_PATTERN = /(尚未注册|未绑定|绑定账户|需要登录|登录云端|刷新账号|设备.*开户)/

/** 判断异常是否由"本机未绑定账户/账号需刷新"引起。 */
export function isAccountUnboundError(error: unknown): boolean {
  const message =
    error instanceof Error ? error.message : typeof error === 'string' ? error : ''
  return ACCOUNT_UNBOUND_PATTERN.test(message)
}

/** 生成类操作的错误提示：未绑定账户时引导用户去账户页重试。 */
export function toGenerationError(error: unknown): string {
  return isAccountUnboundError(error) ? ACCOUNT_UNBOUND_MESSAGE : toChineseError(error)
}
