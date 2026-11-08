import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type { ProjectSummary } from '../../shared/types'
import { localAssetUrl, projectsApi, toChineseError } from '../api/local'
import { Badge, EmptyState, ErrorBanner, Loading, PageHeader } from '../components/ui'
import { summarizePages, type BookStats } from '../lib/project'

interface BookCardData extends ProjectSummary {
  stats?: BookStats
  coverPath?: string
  detailError?: string
}

export function Books() {
  const [books, setBooks] = useState<BookCardData[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [deleting, setDeleting] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const list = await projectsApi.list()
      const enriched = await Promise.all(
        list.map(async (project) => {
          try {
            const book = await projectsApi.get(project.id)
            const cover =
              book.cover?.image || book.pages.find((page) => page.image)?.image
            return {
              ...project,
              stats: summarizePages(book.pages),
              coverPath: cover
            }
          } catch (detailError) {
            return {
              ...project,
              detailError: toChineseError(detailError)
            }
          }
        })
      )
      setBooks(enriched)
    } catch (loadError) {
      setError(toChineseError(loadError))
      setBooks([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function removeBook(book: BookCardData) {
    const name = book.title_cn || '未命名绘本'
    if (!window.confirm(`确定删除《${name}》？项目目录会被彻底删除，无法恢复。`)) {
      return
    }
    setDeleting(book.id)
    setError('')
    try {
      await projectsApi.remove(book.id)
      setBooks((current) => current.filter((item) => item.id !== book.id))
    } catch (deleteError) {
      setError(toChineseError(deleteError))
    } finally {
      setDeleting('')
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="绘本列表"
        description="项目保存在本机，不依赖云端；离线时仍可查看与导出已有绘本。"
        actions={
          <>
            <button type="button" className="button" onClick={() => void load()} disabled={loading}>
              刷新
            </button>
            <Link to="/books/new" className="button button-primary">
              新建绘本
            </Link>
          </>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      {loading ? <Loading label="正在读取绘本列表…" /> : null}

      {!loading && !error && books.length === 0 ? (
        <EmptyState
          title="还没有绘本"
          description="新建一本绘本，填写标题、页数和模板，就可以开始制作了。"
          action={
            <Link to="/books/new" className="button button-primary">
              创建第一本绘本
            </Link>
          }
        />
      ) : null}

      {books.length > 0 ? (
        <div className="book-grid">
          {books.map((book) => {
            const imageUrl =
              book.coverPath && typeof window !== 'undefined' && window.api
                ? localAssetUrl(book.id, book.coverPath)
                : ''
            return (
              <article className="book-card" key={book.id}>
                <Link to={`/books/${book.id}`} className="book-card-main">
                  <div className="book-cover">
                    {imageUrl ? (
                      <img src={imageUrl} alt={`${book.title_cn || '绘本'}封面`} />
                    ) : (
                      <span aria-hidden="true">📖</span>
                    )}
                  </div>
                  <div className="book-info">
                    <h2>{book.title_cn || '未命名绘本'}</h2>
                    <p className="muted">{book.title_en || '未填写英文标题'}</p>
                    <div className="meta-row">
                      <span>{book.page_count} 页</span>
                      <span className="dot-sep">·</span>
                      <span>{book.template_id || '默认模板'}</span>
                      {book.stats ? (
                        <Badge tone={book.stats.tone}>{book.stats.label}</Badge>
                      ) : (
                        <Badge tone="error">读取失败</Badge>
                      )}
                    </div>
                    {book.stats ? (
                      <>
                        <div className="progress-track" aria-hidden="true">
                          <span style={{ width: `${book.stats.percent}%` }} />
                        </div>
                        <p className="muted small">
                          图片 {book.stats.imageDone}/{book.stats.pages} · 配音{' '}
                          {book.stats.audioDone}/{book.stats.pages} · 台词{' '}
                          {book.stats.scriptDone}/{book.stats.pages}
                        </p>
                      </>
                    ) : (
                      <p className="muted small">{book.detailError || '项目详情暂时无法读取'}</p>
                    )}
                  </div>
                </Link>
                <div className="book-card-footer">
                  <span className="muted small">{book.created_at?.slice(0, 10) || '—'}</span>
                  <button
                    type="button"
                    className="button button-small button-danger"
                    disabled={deleting === book.id}
                    onClick={() => void removeBook(book)}
                  >
                    {deleting === book.id ? '删除中…' : '删除'}
                  </button>
                </div>
              </article>
            )
          })}
        </div>
      ) : null}
    </div>
  )
}
