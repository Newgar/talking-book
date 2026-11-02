import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { Book, BookCharacter, BookPage } from '../../shared/types'
import { localAssetUrl, projectsApi, toChineseError } from '../api/local'
import { Badge, ErrorBanner, Loading, NoticeBanner, PageHeader } from '../components/ui'
import { stateLabel, stateTone, summarizePages } from '../lib/project'

interface Draft {
  characterId: string
  animalCn: string
  animalEn: string
  transcriptCn: string
  transcriptEn: string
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
  onSaved
}: {
  projectId: string
  page: BookPage
  characters: BookCharacter[]
  onSaved: (page: BookPage) => void
}) {
  const [draft, setDraft] = useState<Draft>(() => toDraft(page))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [imageBroken, setImageBroken] = useState(false)

  useEffect(() => {
    setDraft(toDraft(page))
  }, [page])

  useEffect(() => {
    setImageBroken(false)
  }, [page.image])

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

  function regenerate() {
    setSaved(false)
    setNotice(
      `第 ${page.number} 页重新生成需要登录云端，请先到「设置」页登录云端账号后再试。`
    )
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
                {character.name_cn}（{character.name_en}）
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
      {audioUrl ? (
        <audio className="page-audio" controls preload="none" src={audioUrl}>
          当前环境不支持音频播放。
        </audio>
      ) : null}

      <footer className="page-card-footer">
        <button
          type="button"
          className="button button-small"
          onClick={regenerate}
          title="重新生成单页插图与配音"
        >
          重新生成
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

  const load = useCallback(async () => {
    if (!id) {
      setError('缺少绘本 ID，请返回列表重新打开')
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      setBook(await projectsApi.get(id))
    } catch (loadError) {
      setBook(null)
      setError(toChineseError(loadError))
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    void load()
  }, [load])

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
              className="button button-primary"
              disabled={exporting}
              onClick={() => void exportDocx()}
            >
              {exporting ? '导出中…' : '导出 docx'}
            </button>
          </>
        }
      />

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

      <div className="page-grid">
        {book.pages.map((page) => (
          <PageCard
            key={page.number}
            projectId={book.meta.id}
            page={page}
            characters={book.characters}
            onSaved={handleSaved}
          />
        ))}
      </div>
    </div>
  )
}
