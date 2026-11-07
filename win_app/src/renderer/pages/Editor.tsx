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
import { Badge, ErrorBanner, Loading, NoticeBanner, PageHeader } from '../components/ui'
import { stateLabel, stateTone, summarizePages } from '../lib/project'
import { jobPageCount, jobProgressPercent, pollJob } from '../lib/pollJob'

interface Draft {
  characterId: string
  animalCn: string
  animalEn: string
  transcriptCn: string
  transcriptEn: string
}

type BatchKind = 'images' | 'audio'

interface BatchJobState {
  kind: BatchKind
  progress: number
  message: string
}

function toDraft(page: BookPage): Draft {
  return {
    characterId: page.character_id,
    animalCn: page.animal_cn,
    animalEn: page.animal_en,
    transcriptCn: page.transcript_cn,
    transcriptEn: page.transcript_en
  }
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
  const [draft, setDraft] = useState<Draft>(() => toDraft(page))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [imageBroken, setImageBroken] = useState(false)
  const [jobProgress, setJobProgress] = useState<number | null>(null)
  const [jobMessage, setJobMessage] = useState('')
  const jobAbort = useRef<AbortController | null>(null)

  useEffect(() => {
    setDraft(toDraft(page))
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
    setSaving(true)
    setError('')
    setNotice('')
    try {
      const updated = await projectsApi.updatePage(projectId, page.number, {
        character_id: draft.characterId,
        animal_cn: draft.animalCn,
        animal_en: draft.animalEn,
        transcript_cn: draft.transcriptCn,
        transcript_en: draft.transcriptEn
      })
      onSaved(updated)
      setSaved(true)
    } catch (saveError) {
      setError(toChineseError(saveError))
    } finally {
      setSaving(false)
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
            <span aria-hidden="true">{page.animal_cn ? '🐾' : '🖼️'}</span>
            <small>{page.image ? '插图暂时无法读取' : '尚未生成插图'}</small>
          </div>
        )}
      </div>

      <div className="page-fields">
        <label className="field">
          <span>角色</span>
          <select
            value={draft.characterId}
            onChange={(event) => setDraft({ ...draft, characterId: event.target.value })}
          >
            {characters.map((character) => (
              <option key={character.id} value={character.id}>
                {character.name_cn}{character.name_en ? `（${character.name_en}）` : ''}
              </option>
            ))}
          </select>
        </label>

        <div className="field-row">
          <label className="field">
            <span>中文单词</span>
            <input
              value={draft.animalCn}
              maxLength={100}
              placeholder="例如：大象"
              onChange={(event) => setDraft({ ...draft, animalCn: event.target.value })}
            />
          </label>
          <label className="field">
            <span>英文单词</span>
            <input
              value={draft.animalEn}
              maxLength={100}
              placeholder="例如：Elephant"
              onChange={(event) => setDraft({ ...draft, animalEn: event.target.value })}
            />
          </label>
        </div>

        <div className="field-row">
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
            <span>英文台词</span>
            <textarea
              rows={2}
              maxLength={1000}
              placeholder="点读台词（英文）"
              value={draft.transcriptEn}
              onChange={(event) => setDraft({ ...draft, transcriptEn: event.target.value })}
            />
          </label>
        </div>
      </div>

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

      <footer className="page-card-footer">
        <button
          type="button"
          className="button button-small"
          disabled={jobProgress !== null || batchBusy}
          onClick={() => void regenerate()}
          title="调用本地接口重新生成这一页插图"
        >
          {jobProgress !== null ? `生成中 ${jobProgress}%` : '重新生成插图'}
        </button>
        <span className="muted small">{saved ? '已保存' : ''}</span>
        <button
          type="button"
          className="button button-small button-primary"
          disabled={saving}
          onClick={() => void save()}
        >
          {saving ? '保存中…' : '保存本页'}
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
