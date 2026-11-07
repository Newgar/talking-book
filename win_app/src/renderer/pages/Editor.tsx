import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { Book, BookCharacter, BookPage } from '../../shared/types'
import {
  ACCOUNT_UNBOUND_MESSAGE,
  generationApi,
  localAssetUrl,
  projectsApi,
  settingsApi,
  toChineseError,
  toGenerationError
} from '../api/local'
import { Badge, ErrorBanner, Loading, Modal, NoticeBanner, PageHeader } from '../components/ui'
import { stateLabel, stateTone, summarizePages } from '../lib/project'
import { jobPageCount, jobProgressPercent, pollJob } from '../lib/pollJob'
import {
  MAX_PAGE_CHARACTERS,
  pageDraftToPayload,
  toPageDraft,
  toggleCharacterId,
  type PageDraft
} from '../lib/pageDraft'

type BatchKind = 'images' | 'audio'
type ReplaceMode = 'specified' | 'random'

interface BatchJobState {
  kind: BatchKind
  progress: number
  message: string
}

function PageCard({
  projectId,
  page,
  characters,
  onSaved,
  onRefresh,
  batchBusy = false,
  registered = null
}: {
  projectId: string
  page: BookPage
  characters: BookCharacter[]
  onSaved: (page: BookPage) => void
  onRefresh: () => Promise<void>
  batchBusy?: boolean
  registered?: boolean | null
}) {
  const [draft, setDraft] = useState<PageDraft>(() => toPageDraft(page))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [imageBroken, setImageBroken] = useState(false)
  const [jobProgress, setJobProgress] = useState<number | null>(null)
  const [jobMessage, setJobMessage] = useState('')
  const [promptLoading, setPromptLoading] = useState(false)
  const [replaceOpen, setReplaceOpen] = useState(false)
  const [replaceMode, setReplaceMode] = useState<ReplaceMode>('specified')
  const [replaceWord, setReplaceWord] = useState('')
  const [replacing, setReplacing] = useState(false)
  const [replaceError, setReplaceError] = useState('')
  const jobAbort = useRef<AbortController | null>(null)

  useEffect(() => {
    setDraft(toPageDraft(page))
  }, [page])

  useEffect(() => {
    setImageBroken(false)
  }, [page.image])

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

  async function regeneratePrompt() {
    if (promptLoading) return
    if (registered === false) {
      setSaved(false)
      setNotice('')
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    if (draft.characterIds.length < 1) {
      setSaved(false)
      setNotice('')
      setError('每页至少需要选择 1 个角色')
      return
    }
    if (draft.characterIds.length > MAX_PAGE_CHARACTERS) {
      setSaved(false)
      setNotice('')
      setError(`每页最多选择 ${MAX_PAGE_CHARACTERS} 个角色`)
      return
    }
    setPromptLoading(true)
    setSaved(false)
    setNotice('')
    setError('')
    try {
      const savedPage = await projectsApi.updatePage(
        projectId,
        page.number,
        pageDraftToPayload(draft)
      )
      onSaved(savedPage)
    } catch (saveError) {
      setError(toChineseError(saveError))
      setPromptLoading(false)
      return
    }
    try {
      const updated = await projectsApi.regeneratePrompt(projectId, page.number)
      onSaved(updated)
      setNotice('生图提示词已更新')
    } catch (promptError) {
      setError(toGenerationError(promptError))
    } finally {
      setPromptLoading(false)
    }
  }

  function openReplace() {
    setSaved(false)
    setNotice('')
    setError('')
    if (registered === false) {
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    setReplaceMode('specified')
    setReplaceWord('')
    setReplaceError('')
    setReplaceOpen(true)
  }

  async function confirmReplace() {
    const word = replaceWord.trim()
    if (replaceMode === 'specified' && !word) {
      setReplaceError('请填写想换成的内容，例如：消防车')
      return
    }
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

  async function regenerate() {
    if (jobProgress !== null) return
    if (registered === false) {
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
    setJobMessage('正在提交生图任务…')
    try {
      const accepted = await generationApi.images(projectId, [page.number])
      const finished = await pollJob(generationApi.job, accepted.job_id, {
        interval: 3000,
        timeout: 5 * 60 * 1000,
        signal: controller.signal,
        onUpdate: (job) => {
          setJobProgress(jobProgressPercent(job))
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
      setJobProgress(null)
      setJobMessage('')
      setError(toGenerationError(jobError))
    } finally {
      if (jobAbort.current === controller) {
        jobAbort.current = null
      }
    }
  }

  const busy = saving || promptLoading || replacing || jobProgress !== null || batchBusy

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
          <img
            src={imageUrl}
            alt={`第 ${page.number} 页插图`}
            loading="lazy"
            onError={() => setImageBroken(true)}
          />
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
          {page.image_prompt || '暂无提示词，可点「重新生成提示词」让 AI 编写'}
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
      {audioUrl ? (
        <audio className="page-audio" controls preload="none" src={audioUrl}>
          当前环境不支持音频播放。
        </audio>
      ) : null}

      <footer className="page-card-footer" style={{ flexWrap: 'wrap' }}>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={() => void regenerate()}
          title="调用本地接口重新生成这一页插图"
        >
          {jobProgress !== null ? `生成中 ${jobProgress}%` : '重新生成插图'}
        </button>
        <button
          type="button"
          className="button button-small"
          disabled={busy}
          onClick={() => void regeneratePrompt()}
          title="让 AI 根据本页内容重写生图提示词，不会自动生图"
        >
          {promptLoading ? '生成提示词中…' : '重新生成提示词'}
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
        open={replaceOpen}
        title={`换一个 · 第 ${page.number} 页`}
        description="AI 会按指定单词或随机主题重新生成本页内容。"
        onClose={() => {
          if (!replacing) setReplaceOpen(false)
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
  const [batchJob, setBatchJob] = useState<BatchJobState | null>(null)
  const [jobNotice, setJobNotice] = useState('')
  const [registered, setRegistered] = useState<boolean | null>(null)
  const batchAbort = useRef<AbortController | null>(null)

  const load = useCallback(async (options: { silent?: boolean } = {}) => {
    if (!id) {
      setError('缺少绘本 ID，请返回列表重新打开')
      setLoading(false)
      return
    }
    if (!options.silent) setLoading(true)
    setError('')
    const [bookResult, settingsResult] = await Promise.allSettled([
      projectsApi.get(id),
      settingsApi.get()
    ])

    if (settingsResult.status === 'fulfilled') {
      setRegistered(settingsResult.value.registered !== false)
    } else {
      setRegistered(null)
    }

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

  useEffect(() => {
    return () => {
      batchAbort.current?.abort()
    }
  }, [])

  function handleSaved(updated: BookPage) {
    setBook((current) => {
      if (!current) return current
      return {
        ...current,
        pages: current.pages.map((page) => (page.number === updated.number ? updated : page))
      }
    })
  }

  async function exportDocx() {
    if (!book) return
    setExporting(true)
    setActionError('')
    setExportMessage('')
    try {
      const result = await projectsApi.exportDocx(book.meta.id)
      setExportMessage(`已导出：${result.path}（共 ${result.pages} 页）`)
    } catch (exportError) {
      setActionError(toChineseError(exportError))
    } finally {
      setExporting(false)
    }
  }

  async function runBatch(kind: BatchKind) {
    if (!book || batchJob) return
    if (registered === false) {
      setActionError(ACCOUNT_UNBOUND_MESSAGE)
      setJobNotice('')
      return
    }
    const controller = new AbortController()
    batchAbort.current = controller
    const label = kind === 'images' ? '整本生图' : '整本配音'
    setActionError('')
    setExportMessage('')
    setJobNotice('')
    setBatchJob({ kind, progress: 0, message: `正在提交${label}任务…` })

    try {
      const accepted =
        kind === 'images'
          ? await generationApi.images(book.meta.id)
          : await generationApi.audio(book.meta.id)
      const finished = await pollJob(generationApi.job, accepted.job_id, {
        interval: 3000,
        timeout: kind === 'images' ? 20 * 60 * 1000 : 15 * 60 * 1000,
        signal: controller.signal,
        onUpdate: (job) => {
          setBatchJob({
            kind,
            progress: jobProgressPercent(job),
            message: job.message?.trim() || `${label}进行中…`
          })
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
        title={book.meta.title_cn || '未命名绘本'}
        description={`${book.meta.title_en || '未填写英文标题'} · ${book.meta.page_count} 页 · 模板 ${book.meta.template_id}`}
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
              {batchJob?.kind === 'images' ? `生图中 ${batchJob.progress}%` : '整本生图'}
            </button>
            <button
              type="button"
              className="button"
              disabled={exporting || batchJob !== null}
              onClick={() => void runBatch('audio')}
              title="为整本绘本生成配音"
            >
              {batchJob?.kind === 'audio' ? `配音中 ${batchJob.progress}%` : '整本配音'}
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

      {registered === false ? (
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
      {exportMessage ? <NoticeBanner message={exportMessage} /> : null}
      {jobNotice ? <NoticeBanner message={jobNotice} /> : null}
      {batchJob ? (
        <div className="job-status job-status-wide" role="status">
          <div className="job-status-row">
            <span>{batchJob.message}</span>
            <strong>{batchJob.progress}%</strong>
          </div>
          <div className="progress-track" aria-hidden="true">
            <span style={{ width: `${batchJob.progress}%` }} />
          </div>
        </div>
      ) : null}

      <div className="page-grid">
        {book.pages.map((page) => (
          <PageCard
            key={page.number}
            projectId={book.meta.id}
            page={page}
            characters={book.characters}
            onSaved={handleSaved}
            onRefresh={() => load({ silent: true })}
            batchBusy={batchJob !== null}
            registered={registered}
          />
        ))}
      </div>
    </div>
  )
}
