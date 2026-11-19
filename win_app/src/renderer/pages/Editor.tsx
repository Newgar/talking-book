import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { Book, BookCharacter, BookPage, GenerationJob } from '../../shared/types'
import {
  ACCOUNT_UNBOUND_MESSAGE,
  generationApi,
  localAssetUrl,
  projectsApi,
  settingsApi,
  templatesApi,
  toChineseError,
  toGenerationError
} from '../api/local'
import { ImagePreview } from '../components/ImagePreview'
import { Badge, ErrorBanner, Loading, Modal, NoticeBanner, PageHeader } from '../components/ui'
import { useAppMode } from '../context/AppModeContext'
import { stateLabel, stateTone, summarizePages } from '../lib/project'
import { jobPageCount, jobProgressFromPages, pollJob } from '../lib/pollJob'
import { nextRefreshDone } from '../lib/jobRefresh'
import { pickResumableJob } from '../lib/recoverJob'
import {
  MAX_PAGE_CHARACTERS,
  pageDraftToPayload,
  toPageDraft,
  toggleCharacterId,
  type PageDraft
} from '../lib/pageDraft'
import {
  MAX_COVER_CHARACTERS,
  coverDraftToPayload,
  toCoverDraft,
  toggleCoverCharacterId,
  validateCoverCharacters,
  type CoverDraft
} from '../lib/coverDraft'
import { duplicateWordMessage, findDuplicateWords } from '../lib/replaceWord'
import {
  COVER_TITLE_CN_MAX,
  COVER_TITLE_EN_MAX,
  clampCoverTitle
} from '../lib/titleLimits'
import {
  editorDescription,
  headerTitleFromBook,
  templateDisplayName,
  templateNameMap
} from '../lib/editorHeader'

type BatchKind = 'images' | 'audio'
type ReplaceMode = 'specified' | 'random'
type VisualMode = 'original' | 'new' | 'custom'

const VISUAL_MODE_OPTIONS: Array<{ value: VisualMode; label: string; hint: string }> = [
  {
    value: 'original',
    label: '原画面描述',
    hint: '沿用当前画面描述和提示词，直接重新生图。'
  },
  {
    value: 'new',
    label: '新画面描述',
    hint: '让 AI 重写画面描述和生图提示词，再重新生图。'
  },
  {
    value: 'custom',
    label: '自定义画面描述',
    hint: '自己填写画面描述，AI 据此重写提示词，再重新生图。'
  }
]

interface BatchJobState {
  kind: BatchKind
  progress: number
  message: string
  /** 已完成 + 失败页数，用于显示 3/12 页。 */
  done?: number
  total?: number
}

/** 把任务快照转成批量进度条状态；页数优先于后端粗粒度 progress。 */
function batchStateFromJob(
  kind: BatchKind,
  job: GenerationJob,
  fallbackMessage: string
): BatchJobState {
  const total = Number(job.total)
  return {
    kind,
    progress: jobProgressFromPages(job),
    message: job.message?.trim() || fallbackMessage,
    done: jobPageCount(job.pages_done) + jobPageCount(job.pages_failed),
    total: Number.isFinite(total) && total > 0 ? total : undefined
  }
}

/** 生成中按钮/状态文案，例如「生图中 3/12 页」。 */
function batchJobLabel(job: BatchJobState): string {
  const label = job.kind === 'images' ? '生图' : '配音'
  const pages = job.total ? ` ${job.done ?? 0}/${job.total} 页` : ''
  return `${label}中${pages}`
}

function PageCard({
  projectId,
  page,
  pages,
  characters,
  onSaved,
  onRefresh,
  onPreview,
  batchBusy = false,
  registered = null
}: {
  projectId: string
  page: BookPage
  pages: BookPage[]
  characters: BookCharacter[]
  onSaved: (page: BookPage) => void
  onRefresh: () => Promise<void>
  onPreview?: (url: string, label: string) => void
  batchBusy?: boolean
  registered?: boolean | null
}) {
  const { mode } = useAppMode()
  const [draft, setDraft] = useState<PageDraft>(() => toPageDraft(page))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [imageBroken, setImageBroken] = useState(false)
  const [jobProgress, setJobProgress] = useState<number | null>(null)
  const [jobMessage, setJobMessage] = useState('')
  const [audioProgress, setAudioProgress] = useState<number | null>(null)
  const [audioMessage, setAudioMessage] = useState('')
  const [visualOpen, setVisualOpen] = useState(false)
  const [visualMode, setVisualMode] = useState<VisualMode>('original')
  const [visualDescription, setVisualDescription] = useState('')
  const [visualError, setVisualError] = useState('')
  const [visualLoading, setVisualLoading] = useState(false)
  const [replaceOpen, setReplaceOpen] = useState(false)
  const [replaceMode, setReplaceMode] = useState<ReplaceMode>('specified')
  const [replaceWord, setReplaceWord] = useState('')
  const [replacing, setReplacing] = useState(false)
  const [replaceError, setReplaceError] = useState('')
  const [duplicateOpen, setDuplicateOpen] = useState(false)
  const [duplicatePages, setDuplicatePages] = useState<number[]>([])
  const [duplicateWord, setDuplicateWord] = useState('')
  const jobAbort = useRef<AbortController | null>(null)
  const audioAbort = useRef<AbortController | null>(null)

  useEffect(() => {
    setDraft(toPageDraft(page))
  }, [page])

  useEffect(() => {
    setImageBroken(false)
  }, [page.image])

  useEffect(() => {
    return () => {
      jobAbort.current?.abort()
      audioAbort.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!saved) return
    const timer = setTimeout(() => setSaved(false), 2500)
    return () => clearTimeout(timer)
  }, [saved])

  const imageUrl =
    page.image && typeof window !== 'undefined' && window.api
      ? localAssetUrl(projectId, page.image)
      : ''
  const audioUrl =
    page.audio && typeof window !== 'undefined' && window.api
      ? localAssetUrl(projectId, page.audio)
      : ''

  async function save() {
    setError('')
    setNotice('')
    if (draft.characterIds.length < 1) {
      setError('每页至少需要选择 1 个角色')
      return
    }
    if (draft.characterIds.length > MAX_PAGE_CHARACTERS) {
      setError(`每页最多选择 ${MAX_PAGE_CHARACTERS} 个角色`)
      return
    }
    setSaving(true)
    try {
      const updated = await projectsApi.updatePage(
        projectId,
        page.number,
        pageDraftToPayload(draft)
      )
      onSaved(updated)
      setSaved(true)
    } catch (saveError) {
      setError(toChineseError(saveError))
    } finally {
      setSaving(false)
    }
  }

  function openVisual() {
    if (jobProgress !== null || audioProgress !== null || batchBusy) return
    setSaved(false)
    setNotice('')
    setError('')
    if (mode === 'cloud' && registered === false) {
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    setVisualMode('original')
    setVisualDescription('')
    setVisualError('')
    setVisualOpen(true)
  }

  async function confirmVisual() {
    if (visualLoading) return
    const description = visualDescription.trim()
    if (visualMode === 'custom' && !description) {
      setVisualError('请填写画面描述，例如：佩奇和乔治在雨后的水坑里跳来跳去')
      return
    }
    const controller = new AbortController()
    jobAbort.current = controller
    setVisualError('')
    setSaved(false)
    setNotice('')
    setError('')
    setVisualLoading(true)
    let submitted = false
    try {
      if (visualMode !== 'original') {
        const updated =
          visualMode === 'custom'
            ? await projectsApi.regenerateVisual(projectId, page.number, {
                visual_description: description
              })
            : await projectsApi.regenerateVisual(projectId, page.number)
        onSaved(updated)
      }
      // 文本请求成功后才进入生图；提交成功即关闭弹窗，沿用页面卡片的进度块。
      setJobProgress(0)
      setJobMessage('正在提交生图任务…')
      const accepted = await generationApi.images(projectId, [page.number])
      submitted = true
      setVisualLoading(false)
      setVisualOpen(false)
      const finished = await pollJob(generationApi.job, accepted.job_id, {
        interval: 3000,
        timeout: 5 * 60 * 1000,
        signal: controller.signal,
        onUpdate: (job) => {
          setJobProgress(jobProgressFromPages(job))
          if (job.message) setJobMessage(job.message)
        }
      })
      setJobProgress(null)
      setJobMessage('')
      const failed = jobPageCount(finished.pages_failed)
      setNotice(
        failed > 0
          ? `第 ${page.number} 页生成完成，但有 ${failed} 页失败，请重试`
          : `第 ${page.number} 页插图已更新`
      )
      await onRefresh()
    } catch (jobError) {
      if (controller.signal.aborted) return
      setVisualLoading(false)
      setJobProgress(null)
      setJobMessage('')
      if (submitted) {
        setError(toGenerationError(jobError))
      } else {
        setVisualError(toGenerationError(jobError))
      }
    } finally {
      if (jobAbort.current === controller) {
        jobAbort.current = null
      }
    }
  }

  function openReplace() {
    setSaved(false)
    setNotice('')
    setError('')
    if (mode === 'cloud' && registered === false) {
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    setReplaceMode('specified')
    setReplaceWord('')
    setReplaceError('')
    setDuplicateOpen(false)
    setDuplicatePages([])
    setDuplicateWord('')
    setReplaceOpen(true)
  }

  async function confirmReplace(skipDuplicateCheck = false) {
    const word = replaceWord.trim()
    if (replaceMode === 'specified' && !word) {
      setReplaceError('请填写想换成的内容，例如：消防车')
      return
    }
    if (replaceMode === 'specified' && !skipDuplicateCheck) {
      const duplicates = findDuplicateWords(word, pages, page.number)
      if (duplicates.length > 0) {
        setDuplicateWord(word)
        setDuplicatePages(duplicates)
        setDuplicateOpen(true)
        return
      }
    }
    setDuplicateOpen(false)
    setReplacing(true)
    setReplaceError('')
    try {
      const updated = await projectsApi.regeneratePage(
        projectId,
        page.number,
        replaceMode === 'specified' ? { mode: 'specified', word_cn: word } : { mode: 'random' }
      )
      onSaved(updated)
      setReplaceOpen(false)
      setNotice(`第 ${page.number} 页内容已重新生成`)
    } catch (replaceFailure) {
      setReplaceError(toGenerationError(replaceFailure))
    } finally {
      setReplacing(false)
    }
  }

  async function regenerateAudio() {
    if (audioProgress !== null) return
    if (mode === 'cloud' && registered === false) {
      setSaved(false)
      setNotice('')
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    const controller = new AbortController()
    audioAbort.current = controller
    setSaved(false)
    setNotice('')
    setError('')
    setAudioProgress(0)
    setAudioMessage('正在提交配音任务…')
    try {
      const accepted = await generationApi.audio(projectId, [page.number])
      const finished = await pollJob(generationApi.job, accepted.job_id, {
        interval: 3000,
        timeout: 5 * 60 * 1000,
        signal: controller.signal,
        onUpdate: (job) => {
          setAudioProgress(jobProgressFromPages(job))
          if (job.message) setAudioMessage(job.message)
        }
      })
      setAudioProgress(null)
      setAudioMessage('')
      const failed = jobPageCount(finished.pages_failed)
      setNotice(
        failed > 0
          ? `第 ${page.number} 页配音完成，但有 ${failed} 页失败，请重试`
          : `第 ${page.number} 页配音已更新`
      )
      await onRefresh()
    } catch (jobError) {
      if (controller.signal.aborted) return
      setAudioProgress(null)
      setAudioMessage('')
      setError(toGenerationError(jobError))
    } finally {
      if (audioAbort.current === controller) {
        audioAbort.current = null
      }
    }
  }

  const busy =
    saving ||
    visualLoading ||
    visualOpen ||
    replacing ||
    jobProgress !== null ||
    audioProgress !== null ||
    batchBusy

  return (
    <article className="page-card">
      <header className="page-card-header">
        <span className="page-number">第 {page.number} 页</span>
        <div className="badge-row">
          <Badge tone={stateTone(page.status?.script)}>台词 {stateLabel(page.status?.script)}</Badge>
          <Badge tone={stateTone(page.status?.image)}>图片 {stateLabel(page.status?.image)}</Badge>
          <Badge tone={stateTone(page.status?.audio)}>音频 {stateLabel(page.status?.audio)}</Badge>
        </div>
      </header>

      <div className="page-thumb">
        {imageUrl && !imageBroken ? (
          <button
            type="button"
            className="thumb-button"
            title="点击查看大图"
            onClick={() => onPreview?.(imageUrl, `第 ${page.number} 页插图`)}
          >
            <img
              src={imageUrl}
              alt={`第 ${page.number} 页插图`}
              loading="lazy"
              onError={() => setImageBroken(true)}
            />
          </button>
        ) : (
          <div className="thumb-placeholder">
            <span aria-hidden="true">{page.word_cn ? '🐾' : '🖼️'}</span>
            <small>{page.image ? '插图暂时无法读取' : '尚未生成插图'}</small>
          </div>
        )}
      </div>

      <div className="page-fields">
        <div className="stack" style={{ gap: 6 }}>
          <span className="muted small">角色（1–{MAX_PAGE_CHARACTERS} 个）</span>
          <div className="inline-actions" role="group" aria-label="本页角色">
            {characters.map((character) => {
              const checked = draft.characterIds.includes(character.id)
              const disabled =
                !checked && draft.characterIds.length >= MAX_PAGE_CHARACTERS
              return (
                <label
                  key={character.id}
                  className={`button button-small${checked ? ' button-primary' : ''}`}
                  title={
                    disabled
                      ? `每页最多选择 ${MAX_PAGE_CHARACTERS} 个角色`
                      : character.name_en || character.name_cn
                  }
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={disabled}
                    onChange={() =>
                      setDraft((current) => ({
                        ...current,
                        characterIds: toggleCharacterId(current.characterIds, character.id)
                      }))
                    }
                  />
                  <span>{character.name_cn || '未命名角色'}</span>
                </label>
              )
            })}
            {characters.length === 0 ? <span className="muted small">角色库为空</span> : null}
          </div>
          <small className="muted">
            已选 {draft.characterIds.length} / {MAX_PAGE_CHARACTERS}，至少选择 1 个
          </small>
        </div>

        <div className="field-row">
          <label className="field">
            <span>中文单词</span>
            <input
              value={draft.wordCn}
              maxLength={100}
              placeholder="例如：大象"
              onChange={(event) => setDraft({ ...draft, wordCn: event.target.value })}
            />
          </label>
          <label className="field">
            <span>英文单词</span>
            <input
              value={draft.wordEn}
              maxLength={100}
              placeholder="例如：Elephant"
              onChange={(event) => setDraft({ ...draft, wordEn: event.target.value })}
            />
          </label>
        </div>

        <label className="field">
          <span>中文台词</span>
          <textarea
            rows={2}
            maxLength={1000}
            placeholder="点读台词（中文）"
            value={draft.transcriptCn}
            onChange={(event) => setDraft({ ...draft, transcriptCn: event.target.value })}
          />
        </label>

        <label className="field">
          <span>画面描述</span>
          <textarea
            rows={3}
            maxLength={2000}
            placeholder="描述这一页的画面，例如：佩奇在动物园里指着大象"
            value={draft.visualDescription}
            onChange={(event) =>
              setDraft({ ...draft, visualDescription: event.target.value })
            }
          />
        </label>
      </div>

      <details className="muted small">
        <summary>生图提示词（只读）</summary>
        <p style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', margin: '6px 0 0' }}>
          {page.image_prompt || '暂无提示词，可点「重新生成插图」并选择让 AI 重写'}
        </p>
      </details>

      {error ? <ErrorBanner message={error} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}
      {jobProgress !== null ? (
        <div className="job-status" role="status">
          <div className="job-status-row">
            <span>{jobMessage || '正在生成插图…'}</span>
            <strong>{jobProgress}%</strong>
          </div>
          <div className="progress-track" aria-hidden="true">
            <span style={{ width: `${jobProgress}%` }} />
          </div>
        </div>
      ) : null}
      {audioProgress !== null ? (
        <div className="job-status" role="status">
          <div className="job-status-row">
            <span>{audioMessage || '正在生成配音…'}</span>
            <strong>{audioProgress}%</strong>
          </div>
          <div className="progress-track" aria-hidden="true">
            <span style={{ width: `${audioProgress}%` }} />
          </div>
        </div>
      ) : null}

      <div className="stack" style={{ gap: 6 }}>
        <span className="muted small">配音</span>
        {audioUrl ? (
          <audio className="page-audio" controls preload="none" src={audioUrl}>
            当前环境不支持音频播放。
          </audio>
        ) : (
          <p className="muted small" style={{ margin: 0 }}>
            尚未生成配音
          </p>
        )}
      </div>

      <footer className="page-card-footer" style={{ flexWrap: 'wrap' }}>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={openVisual}
          title="选择画面描述方式，再重新生成这一页插图"
        >
          {jobProgress !== null ? `生成中 ${jobProgress}%` : '重新生成插图'}
        </button>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={() => void regenerateAudio()}
          title="调用本地接口重新生成这一页配音"
        >
          {audioProgress !== null ? `配音中 ${audioProgress}%` : '重新生成配音'}
        </button>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={openReplace}
          title="让 AI 重新生成本页的单词、台词与画面描述"
        >
          {replacing ? '换内容中…' : '换一个'}
        </button>
        <span className="muted small">{saved ? '已保存' : ''}</span>
        <button
          type="button"
          className="button button-small button-primary"
          disabled={saving || replacing}
          onClick={() => void save()}
        >
          {saving ? '保存中…' : '保存本页'}
        </button>
      </footer>

      <Modal
        open={visualOpen}
        title={`重新生成插图 · 第 ${page.number} 页`}
        description="先确定画面描述，再重新生图。"
        onClose={() => {
          if (visualLoading) return
          setVisualOpen(false)
        }}
        footer={
          <div className="inline-actions">
            <button
              type="button"
              className="button"
              disabled={visualLoading}
              onClick={() => setVisualOpen(false)}
            >
              取消
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={visualLoading}
              onClick={() => void confirmVisual()}
            >
              {visualLoading ? '处理中…' : '确认'}
            </button>
          </div>
        }
      >
        <div className="stack">
          <div className="stack" role="radiogroup" aria-label="画面描述方式">
            {VISUAL_MODE_OPTIONS.map((option) => (
              <label
                key={option.value}
                className="inline-actions"
                style={{ alignItems: 'flex-start', gap: 8 }}
              >
                <input
                  type="radio"
                  name={`visual-mode-${page.number}`}
                  checked={visualMode === option.value}
                  disabled={visualLoading}
                  onChange={() => {
                    setVisualMode(option.value)
                    setVisualError('')
                  }}
                />
                <span>
                  <strong>{option.label}</strong>
                  <span className="muted small" style={{ display: 'block' }}>
                    {option.hint}
                  </span>
                </span>
              </label>
            ))}
          </div>

          {visualMode === 'custom' ? (
            <label className="field">
              <span>画面描述</span>
              <textarea
                rows={3}
                maxLength={2000}
                placeholder="例如：佩奇和乔治在雨后的水坑里跳来跳去"
                value={visualDescription}
                disabled={visualLoading}
                onChange={(event) => {
                  setVisualDescription(event.target.value)
                  if (visualError) setVisualError('')
                }}
              />
            </label>
          ) : null}

          {visualError ? <ErrorBanner message={visualError} /> : null}
        </div>
      </Modal>

      <Modal
        open={replaceOpen}
        title={`换一个 · 第 ${page.number} 页`}
        description="AI 会按指定单词或随机主题重新生成本页内容。"
        onClose={() => {
          if (replacing) return
          // 重复确认弹窗还开着时，不关闭第一个弹窗，避免一起消失。
          if (duplicateOpen) return
          setReplaceOpen(false)
        }}
        footer={
          <div className="inline-actions">
            <button
              type="button"
              className="button"
              disabled={replacing}
              onClick={() => setReplaceOpen(false)}
            >
              取消
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={replacing}
              onClick={() => void confirmReplace()}
            >
              {replacing ? '生成中…' : '确认更换'}
            </button>
          </div>
        }
      >
        <div className="stack">
          <div className="banner banner-notice" role="alert">
            <span>
              AI 将重新生成本页内容，现有单词、台词、画面描述和提示词都会被替换，旧插图/音频会失效。
            </span>
          </div>

          <label className="field">
            <span>更换方式</span>
            <select
              value={replaceMode}
              disabled={replacing}
              onChange={(event) => {
                setReplaceMode(event.target.value as ReplaceMode)
                setReplaceError('')
              }}
            >
              <option value="specified">指定内容</option>
              <option value="random">随机内容</option>
            </select>
          </label>

          {replaceMode === 'specified' ? (
            <label className="field">
              <span>想换成什么</span>
              <input
                value={replaceWord}
                maxLength={100}
                placeholder="想换成什么，例如：消防车"
                disabled={replacing}
                onChange={(event) => {
                  setReplaceWord(event.target.value)
                  if (replaceError) setReplaceError('')
                }}
              />
            </label>
          ) : null}

          {replaceError ? <ErrorBanner message={replaceError} /> : null}
        </div>
      </Modal>

      <Modal
        open={duplicateOpen}
        title="单词重复确认"
        description={`换一个 · 第 ${page.number} 页`}
        onClose={() => {
          if (!replacing) setDuplicateOpen(false)
        }}
        footer={
          <div className="inline-actions">
            <button
              type="button"
              className="button"
              disabled={replacing}
              onClick={() => setDuplicateOpen(false)}
            >
              取消
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={replacing}
              onClick={() => void confirmReplace(true)}
            >
              {replacing ? '生成中…' : '仍然生成'}
            </button>
          </div>
        }
      >
        <div className="banner banner-notice" role="alert">
          <span>{duplicateWordMessage(duplicateWord, duplicatePages)}</span>
        </div>
      </Modal>
    </article>
  )
}

function CoverCard({
  projectId,
  book,
  onSaved,
  onRefresh,
  onTitleDraftChange,
  onPreview,
  batchBusy = false,
  registered = null
}: {
  projectId: string
  book: Book
  onSaved: (book: Book) => void
  onRefresh: () => Promise<void>
  onTitleDraftChange?: (titleCn: string, titleEn: string) => void
  onPreview?: (url: string, label: string) => void
  batchBusy?: boolean
  registered?: boolean | null
}) {
  const { mode } = useAppMode()
  const [draft, setDraft] = useState<CoverDraft>(() => toCoverDraft(book))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [imageBroken, setImageBroken] = useState(false)
  const [jobProgress, setJobProgress] = useState<number | null>(null)
  const [jobMessage, setJobMessage] = useState('')
  const [promptLoading, setPromptLoading] = useState(false)
  const jobAbort = useRef<AbortController | null>(null)

  const coverSignature = JSON.stringify([
    book.meta.title_cn,
    book.meta.title_en,
    book.cover?.visual_description,
    book.cover?.character_ids
  ])

  // 只有服务端封面字段发生变化时才重置草稿，避免保存单页时冲掉未保存的封面编辑。
  useEffect(() => {
    setDraft(toCoverDraft(book))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [coverSignature])

  useEffect(() => {
    setImageBroken(false)
  }, [book.cover?.image])

  useEffect(() => {
    return () => {
      jobAbort.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!saved) return
    const timer = setTimeout(() => setSaved(false), 2500)
    return () => clearTimeout(timer)
  }, [saved])

  const imageUrl =
    book.cover?.image && typeof window !== 'undefined' && window.api
      ? localAssetUrl(projectId, book.cover.image)
      : ''

  /** 提交草稿差异；无变化时返回当前 book。 */
  async function persistCover(): Promise<Book | null> {
    const payload = coverDraftToPayload(draft, book)
    if (Object.keys(payload).length === 0) return book
    try {
      const updated = await projectsApi.updateCover(projectId, payload)
      onSaved(updated)
      return updated
    } catch (saveError) {
      setError(toChineseError(saveError))
      return null
    }
  }

  async function saveCover() {
    if (saving || promptLoading) return
    setError('')
    setNotice('')
    const validation = validateCoverCharacters(draft.characterIds)
    if (validation) {
      setError(validation)
      return
    }
    setSaving(true)
    setSaved(false)
    try {
      const updated = await persistCover()
      if (!updated) return
      setDraft(toCoverDraft(updated))
      setSaved(true)
      setNotice(updated === book ? '封面已经是保存状态' : '封面已保存')
    } finally {
      setSaving(false)
    }
  }

  async function regeneratePrompt() {
    if (promptLoading) return
    setSaved(false)
    setNotice('')
    if (mode === 'cloud' && registered === false) {
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    const validation = validateCoverCharacters(draft.characterIds)
    if (validation) {
      setError(validation)
      return
    }
    setError('')
    setPromptLoading(true)
    try {
      const savedBook = await persistCover()
      if (!savedBook) return
      const updated = await projectsApi.regenerateCoverPrompt(projectId)
      onSaved(updated)
      setDraft(toCoverDraft(updated))
      setNotice('封面提示词已更新')
    } catch (promptError) {
      setError(toGenerationError(promptError))
    } finally {
      setPromptLoading(false)
    }
  }

  async function regenerateImage() {
    if (jobProgress !== null) return
    if (mode === 'cloud' && registered === false) {
      setSaved(false)
      setNotice('')
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    const controller = new AbortController()
    jobAbort.current = controller
    setSaved(false)
    setNotice('')
    setError('')
    setJobProgress(0)
    setJobMessage('正在提交封面生图任务…')
    try {
      const accepted = await generationApi.images(projectId, [], { includeCover: true })
      await pollJob(generationApi.job, accepted.job_id, {
        interval: 3000,
        timeout: 5 * 60 * 1000,
        signal: controller.signal,
        onUpdate: (job) => {
          setJobProgress(jobProgressFromPages(job))
          if (job.message) setJobMessage(job.message)
        }
      })
      setJobProgress(null)
      setJobMessage('')
      setNotice('封面插图已更新')
      await onRefresh()
    } catch (jobError) {
      if (controller.signal.aborted) return
      setJobProgress(null)
      setJobMessage('')
      setError(toGenerationError(jobError))
    } finally {
      if (jobAbort.current === controller) {
        jobAbort.current = null
      }
    }
  }

  const busy = saving || promptLoading || jobProgress !== null || batchBusy

  return (
    <article className="page-card cover-card">
      <header className="page-card-header">
        <span className="page-number">封面</span>
        <div className="badge-row">
          <Badge tone={stateTone(book.cover?.status?.image)}>
            图片 {stateLabel(book.cover?.status?.image)}
          </Badge>
        </div>
      </header>

      <div className="page-thumb">
        {imageUrl && !imageBroken ? (
          <button
            type="button"
            className="thumb-button"
            title="点击查看大图"
            onClick={() => onPreview?.(imageUrl, '封面插图')}
          >
            <img
              src={imageUrl}
              alt="封面插图"
              loading="lazy"
              onError={() => setImageBroken(true)}
            />
          </button>
        ) : (
          <div className="thumb-placeholder">
            <span aria-hidden="true">📕</span>
            <small>{book.cover?.image ? '封面暂时无法读取' : '尚未生成封面'}</small>
          </div>
        )}
      </div>

      <div className="page-fields">
        <div className="field-row">
          <label className="field">
            <span>中文标题</span>
            <input
              value={draft.titleCn}
              maxLength={COVER_TITLE_CN_MAX}
              placeholder="例如：动物园的一天"
              onChange={(event) => {
                const titleCn = clampCoverTitle(event.target.value, COVER_TITLE_CN_MAX)
                setDraft({ ...draft, titleCn })
                onTitleDraftChange?.(titleCn, draft.titleEn)
              }}
            />
            <small className="muted small">
              中文标题 {draft.titleCn.length}/{COVER_TITLE_CN_MAX}
            </small>
          </label>
          <label className="field">
            <span>英文标题</span>
            <input
              value={draft.titleEn}
              maxLength={COVER_TITLE_EN_MAX}
              placeholder="例如：A Day at the Zoo"
              onChange={(event) => {
                const titleEn = clampCoverTitle(event.target.value, COVER_TITLE_EN_MAX)
                setDraft({ ...draft, titleEn })
                onTitleDraftChange?.(draft.titleCn, titleEn)
              }}
            />
            <small className="muted small">
              英文标题 {draft.titleEn.length}/{COVER_TITLE_EN_MAX}（空格计入）
            </small>
          </label>
        </div>

        <label className="field">
          <span>画面描述</span>
          <textarea
            rows={3}
            maxLength={2000}
            placeholder="描述封面画面，例如：佩奇和乔治站在动物园门口"
            value={draft.visualDescription}
            onChange={(event) =>
              setDraft({ ...draft, visualDescription: event.target.value })
            }
          />
        </label>

        <div className="stack" style={{ gap: 6 }}>
          <span className="muted small">封面角色（1–{MAX_COVER_CHARACTERS} 个）</span>
          <div className="inline-actions" role="group" aria-label="封面角色">
            {book.characters.map((character) => {
              const checked = draft.characterIds.includes(character.id)
              const disabled =
                !checked && draft.characterIds.length >= MAX_COVER_CHARACTERS
              return (
                <label
                  key={character.id}
                  className={`button button-small${checked ? ' button-primary' : ''}`}
                  title={
                    disabled
                      ? `封面最多选择 ${MAX_COVER_CHARACTERS} 个角色`
                      : character.name_en || character.name_cn
                  }
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={disabled}
                    onChange={() =>
                      setDraft((current) => ({
                        ...current,
                        characterIds: toggleCoverCharacterId(
                          current.characterIds,
                          character.id
                        )
                      }))
                    }
                  />
                  <span>{character.name_cn || '未命名角色'}</span>
                </label>
              )
            })}
            {book.characters.length === 0 ? <span className="muted small">角色库为空</span> : null}
          </div>
          <small className="muted">
            已选 {draft.characterIds.length} / {MAX_COVER_CHARACTERS}，至少选择 1 个
          </small>
        </div>
      </div>

      <details className="muted small">
        <summary>封面提示词（只读）</summary>
        <p style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', margin: '6px 0 0' }}>
          {book.cover?.image_prompt || '暂无提示词，可点「重新生成提示词」让 AI 编写'}
        </p>
      </details>

      {error ? <ErrorBanner message={error} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}
      {jobProgress !== null ? (
        <div className="job-status" role="status">
          <div className="job-status-row">
            <span>{jobMessage || '正在生成封面…'}</span>
            <strong>{jobProgress}%</strong>
          </div>
          <div className="progress-track" aria-hidden="true">
            <span style={{ width: `${jobProgress}%` }} />
          </div>
        </div>
      ) : null}

      <footer className="page-card-footer" style={{ flexWrap: 'wrap' }}>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={() => void regenerateImage()}
          title="调用本地接口重新生成封面插图"
        >
          {jobProgress !== null ? `生成中 ${jobProgress}%` : '重新生成插图'}
        </button>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={() => void regeneratePrompt()}
          title="先保存封面草稿，再让 AI 重写封面提示词，不会自动生图"
        >
          {promptLoading ? '生成提示词中…' : '重新生成提示词'}
        </button>
        <span className="muted small">{saved ? '已保存' : ''}</span>
        <button
          type="button"
          className="button button-small button-primary"
          disabled={saving || promptLoading}
          onClick={() => void saveCover()}
        >
          {saving ? '保存中…' : '保存封面'}
        </button>
      </footer>
    </article>
  )
}

export function Editor() {
  const { id } = useParams<{ id: string }>()
  const [book, setBook] = useState<Book | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [exporting, setExporting] = useState(false)
  const [exportMessage, setExportMessage] = useState('')
  const [exportedPath, setExportedPath] = useState('')
  const [batchJob, setBatchJob] = useState<BatchJobState | null>(null)
  const [jobNotice, setJobNotice] = useState('')
  const [registered, setRegistered] = useState<boolean | null>(null)
  const { mode } = useAppMode()
  const [headerTitleCn, setHeaderTitleCn] = useState('')
  const [headerTitleEn, setHeaderTitleEn] = useState('')
  const [templateNames, setTemplateNames] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<{ url: string; label: string } | null>(null)
  const batchAbort = useRef<AbortController | null>(null)
  const restoreAbort = useRef<AbortController | null>(null)
  const restoreProject = useRef<string | null>(null)
  const handledJobIds = useRef<Set<string>>(new Set())
  const restoring = useRef(false)
  const restoreCancelled = useRef(false)
  const disposed = useRef(false)

  const load = useCallback(async (options: { silent?: boolean } = {}) => {
    if (!id) {
      setError('缺少绘本 ID，请返回列表重新打开')
      setLoading(false)
      return
    }
    if (!options.silent) setLoading(true)
    setError('')
    const [bookResult, settingsResult, templateResult] = await Promise.allSettled([
      projectsApi.get(id),
      settingsApi.get(),
      templatesApi.list()
    ])

    if (settingsResult.status === 'fulfilled') {
      setRegistered(settingsResult.value.registered !== false)
    } else {
      setRegistered(null)
    }

    // 模板列表失败时清空映射，页头会回退显示 template_id。
    setTemplateNames(
      templateResult.status === 'fulfilled' ? templateNameMap(templateResult.value) : {}
    )

    if (bookResult.status === 'fulfilled') {
      setBook(bookResult.value)
    } else {
      setBook(null)
      setError(toChineseError(bookResult.reason))
    }
    if (!options.silent) setLoading(false)
  }, [id])

  useEffect(() => {
    void load()
  }, [load])

  /**
   * 重新进入编辑器时恢复仍在运行的生图/配音任务：
   * 每次只挂一个任务，结束后再查一次，继续恢复下一个。
   */
  const resumeProjectJobs = useCallback(
    async (projectId: string) => {
      if (restoring.current) return
      restoring.current = true
      try {
        for (;;) {
          if (
            disposed.current ||
            restoreCancelled.current ||
            restoreAbort.current?.signal.aborted
          ) {
            break
          }
          const { jobs } = await generationApi.projectJobs(projectId)
          if (disposed.current) break
          const job = pickResumableJob(jobs, handledJobIds.current)
          if (!job) {
            setBatchJob(null)
            break
          }
          handledJobIds.current.add(job.id)

          const kind: BatchKind = job.kind === 'audio' ? 'audio' : 'images'
          const label = kind === 'images' ? '整本生图' : '整本配音'
          const controller = new AbortController()
          restoreAbort.current = controller
          setBatchJob(batchStateFromJob(kind, job, `${label}进行中…`))

          // 逐页完成即静默刷新，和手动整本生成保持一致。
          let refreshedDone = jobPageCount(job.pages_done)
          let refreshing = false
          const refreshProgress = () => {
            if (refreshing) return
            refreshing = true
            void load({ silent: true })
              .catch(() => undefined)
              .finally(() => {
                refreshing = false
              })
          }

          try {
            const finished = await pollJob(generationApi.job, job.id, {
              interval: 3000,
              timeout: kind === 'images' ? 20 * 60 * 1000 : 15 * 60 * 1000,
              signal: controller.signal,
              onUpdate: (current) => {
                setBatchJob(batchStateFromJob(kind, current, `${label}进行中…`))
                if (!refreshing) {
                  const nextDone = nextRefreshDone(refreshedDone, current)
                  if (nextDone > refreshedDone) {
                    refreshedDone = nextDone
                    refreshProgress()
                  }
                }
              }
            })
            if (controller.signal.aborted || disposed.current) break
            // 不立刻清空 batchJob，避免查询下一个任务前按钮短暂可用造成重复轮询。
            const done = jobPageCount(finished.pages_done)
            const failed = jobPageCount(finished.pages_failed)
            setJobNotice(
              `${label}完成：成功 ${done} 页` +
                (failed > 0 ? `，失败 ${failed} 页，可对失败页单独重试` : '')
            )
            await load({ silent: true })
          } catch (jobError) {
            if (controller.signal.aborted) break
            setBatchJob(null)
            setActionError(toGenerationError(jobError))
          } finally {
            if (restoreAbort.current === controller) {
              restoreAbort.current = null
            }
          }
        }
      } catch {
        // 恢复查询失败时静默忽略，用户仍可手动刷新或重新生成。
        if (!disposed.current && !restoreCancelled.current) setBatchJob(null)
      } finally {
        restoring.current = false
      }
    },
    [load]
  )

  // 同一项目只自动恢复一次；静默刷新不会重复挂轮询。
  useEffect(() => {
    const projectId = book?.meta.id
    if (!projectId || restoreProject.current === projectId) return
    restoreProject.current = projectId
    restoreCancelled.current = false
    void resumeProjectJobs(projectId)
  }, [book?.meta.id, resumeProjectJobs])

  // 切换绘本、刷新或封面保存成功后，以服务端 meta 为准同步页头标题。
  useEffect(() => {
    const titles = headerTitleFromBook(book)
    setHeaderTitleCn(titles.titleCn)
    setHeaderTitleEn(titles.titleEn)
  }, [book?.meta.id, book?.meta.title_cn, book?.meta.title_en])

  useEffect(() => {
    disposed.current = false
    return () => {
      disposed.current = true
      batchAbort.current?.abort()
      restoreAbort.current?.abort()
    }
  }, [])

  /** 封面标题输入时实时同步页头，不必等保存。 */
  function handleCoverTitleDraft(titleCn: string, titleEn: string) {
    setHeaderTitleCn(titleCn)
    setHeaderTitleEn(titleEn)
  }

  function handleSaved(updated: BookPage) {
    setBook((current) => {
      if (!current) return current
      return {
        ...current,
        pages: current.pages.map((page) => (page.number === updated.number ? updated : page))
      }
    })
  }

  /** 封面接口返回整本 book，直接以返回值为准刷新页面数据。 */
  function handleCoverSaved(updated: Book) {
    setBook(updated)
  }

  async function exportDocx() {
    if (!book) return
    setExporting(true)
    setActionError('')
    setExportMessage('')
    setExportedPath('')
    try {
      const result = await projectsApi.exportDocx(book.meta.id)
      setExportMessage('导出成功')
      setExportedPath(result.path)
    } catch (exportError) {
      setActionError(toChineseError(exportError))
    } finally {
      setExporting(false)
    }
  }

  /** 在系统文件管理器中选中刚导出的文件；浏览器环境不提供该入口。 */
  async function revealExport() {
    if (!exportedPath) return
    const bridge = typeof window !== 'undefined' ? window.api : undefined
    if (!bridge?.showItemInFolder) {
      setActionError('当前环境不支持打开文件夹')
      return
    }
    try {
      const result = await bridge.showItemInFolder(exportedPath)
      if (result && !result.ok) {
        setActionError(result.error || '打开文件夹失败')
      }
    } catch {
      setActionError('打开文件夹失败')
    }
  }

  async function runBatch(kind: BatchKind) {
    if (!book || batchJob) return
    if (mode === 'cloud' && registered === false) {
      setActionError(ACCOUNT_UNBOUND_MESSAGE)
      setJobNotice('')
      return
    }
    // 用户主动提交新任务时，接管轮询，避免和恢复逻辑重复。
    restoreCancelled.current = true
    restoreAbort.current?.abort()
    restoreAbort.current = null
    const controller = new AbortController()
    batchAbort.current = controller
    const label = kind === 'images' ? '整本生图' : '整本配音'
    setActionError('')
    setExportMessage('')
    setExportedPath('')
    setJobNotice('')
    setBatchJob({ kind, progress: 0, message: `正在提交${label}任务…` })

    try {
      const accepted =
        kind === 'images'
          ? await generationApi.images(book.meta.id, undefined, { includeCover: true })
          : await generationApi.audio(book.meta.id)

      // 逐页完成即刷新：记录已刷新的完成页数，并用 in-flight 标记避免刷新堆叠。
      let refreshedDone = 0
      let refreshing = false
      const refreshProgress = () => {
        if (refreshing) return
        refreshing = true
        void load({ silent: true })
          .catch(() => undefined)
          .finally(() => {
            refreshing = false
          })
      }

      const finished = await pollJob(generationApi.job, accepted.job_id, {
        interval: 3000,
        timeout: kind === 'images' ? 20 * 60 * 1000 : 15 * 60 * 1000,
        signal: controller.signal,
        onUpdate: (job) => {
          setBatchJob(batchStateFromJob(kind, job, `${label}进行中…`))
          // 上一次刷新还没回来时先不记录，等下一轮轮询再补刷，避免刷新堆叠。
          if (!refreshing) {
            const nextDone = nextRefreshDone(refreshedDone, job)
            if (nextDone > refreshedDone) {
              refreshedDone = nextDone
              refreshProgress()
            }
          }
        }
      })
      setBatchJob(null)
      const done = jobPageCount(finished.pages_done)
      const failed = jobPageCount(finished.pages_failed)
      setJobNotice(
        `${label}完成：成功 ${done} 页` +
          (failed > 0 ? `，失败 ${failed} 页，可对失败页单独重试` : '')
      )
      await load({ silent: true })
    } catch (jobError) {
      if (controller.signal.aborted) return
      setBatchJob(null)
      setActionError(toGenerationError(jobError))
    } finally {
      if (batchAbort.current === controller) {
        batchAbort.current = null
      }
    }
  }

  if (loading) {
    return (
      <div className="page">
        <Loading label="正在读取绘本…" />
      </div>
    )
  }

  if (!book) {
    return (
      <div className="page">
        <PageHeader
          title="绘本编辑器"
          actions={
            <Link to="/books" className="button">
              返回列表
            </Link>
          }
        />
        <ErrorBanner message={error || '绘本不存在或已被删除'} onRetry={() => void load()} />
      </div>
    )
  }

  const stats = summarizePages(book.pages)

  return (
    <div className="page">
      <PageHeader
        title={headerTitleCn || '未命名绘本'}
        description={editorDescription({
          titleEn: headerTitleEn,
          pageCount: book.meta.page_count,
          templateId: book.meta.template_id,
          templateName: templateDisplayName(book.meta.template_id, templateNames)
        })}
        actions={
          <>
            <Link to="/books" className="button">
              返回列表
            </Link>
            <button type="button" className="button" onClick={() => void load()}>
              刷新
            </button>
            <button
              type="button"
              className="button"
              disabled={exporting || batchJob !== null}
              onClick={() => void runBatch('images')}
              title="为整本绘本生成插图"
            >
              {batchJob?.kind === 'images' ? batchJobLabel(batchJob) : '整本生图'}
            </button>
            <button
              type="button"
              className="button"
              disabled={exporting || batchJob !== null}
              onClick={() => void runBatch('audio')}
              title="为整本绘本生成配音"
            >
              {batchJob?.kind === 'audio' ? batchJobLabel(batchJob) : '整本配音'}
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={exporting}
              onClick={() => void exportDocx()}
            >
              {exporting ? '导出中…' : '导出 docx'}
            </button>
          </>
        }
      />

      {mode === 'cloud' && registered === false ? (
        <div className="banner banner-notice" role="status">
          <span>{ACCOUNT_UNBOUND_MESSAGE}</span>
          <Link to="/account" className="button button-small">
            前往账户页
          </Link>
        </div>
      ) : null}

      <div className="stats-row">
        <div className="stat">
          <strong>{stats.pages}</strong>
          <span>总页数</span>
        </div>
        <div className="stat">
          <strong>{stats.imageDone}</strong>
          <span>插图完成</span>
        </div>
        <div className="stat">
          <strong>{stats.audioDone}</strong>
          <span>配音完成</span>
        </div>
        <div className="stat">
          <strong>{stats.percent}%</strong>
          <span>整体进度</span>
        </div>
        <Badge tone={stats.tone}>{stats.label}</Badge>
      </div>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {actionError ? <ErrorBanner message={actionError} /> : null}
      {exportMessage ? (
        <NoticeBanner
          message={exportMessage}
          action={
            exportedPath && typeof window !== 'undefined' && window.api?.showItemInFolder ? (
              <button
                type="button"
                className="button button-small"
                onClick={() => void revealExport()}
              >
                立即查看
              </button>
            ) : undefined
          }
        />
      ) : null}
      {jobNotice ? <NoticeBanner message={jobNotice} /> : null}
      {batchJob ? (
        <div className="job-status job-status-wide" role="status">
          <div className="job-status-row">
            <span>{batchJob.message}</span>
            <strong>
              {batchJobLabel(batchJob)} · {batchJob.progress}%
            </strong>
          </div>
          <div className="progress-track" aria-hidden="true">
            <span style={{ width: `${batchJob.progress}%` }} />
          </div>
        </div>
      ) : null}

      <div className="page-grid">
        <CoverCard
          key="cover"
          projectId={book.meta.id}
          book={book}
          onSaved={handleCoverSaved}
          onRefresh={() => load({ silent: true })}
          onTitleDraftChange={handleCoverTitleDraft}
          onPreview={(url, label) => setPreview({ url, label })}
          batchBusy={batchJob !== null}
          registered={registered}
        />
        {book.pages.map((page) => (
          <PageCard
            key={page.number}
            projectId={book.meta.id}
            page={page}
            pages={book.pages}
            characters={book.characters}
            onSaved={handleSaved}
            onRefresh={() => load({ silent: true })}
            onPreview={(url, label) => setPreview({ url, label })}
            batchBusy={batchJob !== null}
            registered={registered}
          />
        ))}
      </div>

      <ImagePreview
        src={preview?.url ?? ''}
        alt={preview?.label}
        open={preview !== null}
        onClose={() => setPreview(null)}
      />
    </div>
  )
}
