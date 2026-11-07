import { useCallback, useEffect, useState } from 'react'
import type { ArtStyle, Character } from '../../shared/types'
import {
  characterRefUrl,
  charactersApi,
  primaryRefImage,
  stylesApi,
  toChineseError
} from '../api/local'
import { CharacterDetailDialog } from '../components/CharacterDetailDialog'
import { CharacterDialog } from '../components/CharacterDialog'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Loading,
  NoticeBanner,
  PageHeader
} from '../components/ui'

const ORIGIN_LABEL: Record<string, string> = {
  original: '原创角色',
  existing: '已有角色'
}

export function Characters() {
  const [characters, setCharacters] = useState<Character[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [deleting, setDeleting] = useState('')
  const [dialogOpen, setDialogOpen] = useState(false)
  const [detail, setDetail] = useState<Character | null>(null)
  const [styles, setStyles] = useState<ArtStyle[]>([])

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setCharacters(await charactersApi.list())
    } catch (loadError) {
      setError(toChineseError(loadError))
      setCharacters([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    let cancelled = false
    stylesApi
      .list()
      .then((list) => {
        if (!cancelled) setStyles(list)
      })
      .catch(() => {
        // 画风列表读取失败时保持空数组，详情弹窗回退内置中文名。
      })
    return () => {
      cancelled = true
    }
  }, [])

  function openCreate() {
    setDialogOpen(true)
  }

  async function handleSaved(saved: Character) {
    setNotice(`已保存角色「${saved.name_cn}」`)
    setDialogOpen(false)
    await load()
  }

  async function remove(character: Character) {
    if (!window.confirm(`确定删除角色「${character.name_cn}」？已有绘本里的引用不会自动修改。`)) {
      return
    }
    setDeleting(character.id)
    setError('')
    setNotice('')
    try {
      await charactersApi.remove(character.id)
      setCharacters((current) => current.filter((item) => item.id !== character.id))
    } catch (deleteError) {
      setError(toChineseError(deleteError))
    } finally {
      setDeleting('')
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="绘本角色库"
        description="绘本角色可以跨绘本复用。点击「新建绘本角色」生成形象与音色。"
        actions={
          <>
            <button
              type="button"
              className="button"
              onClick={() => void load()}
              disabled={loading}
            >
              刷新
            </button>
            <button type="button" className="button button-primary" onClick={openCreate}>
              新建绘本角色
            </button>
          </>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}

      <section className="panel">
        {loading ? <Loading label="正在读取绘本角色库…" /> : null}
        {!loading && characters.length === 0 ? (
          <EmptyState
            icon="🎭"
            title="绘本角色库还是空的"
            description="点击「新建绘本角色」，填好资料后生成第一个绘本角色形象。"
            action={
              <button type="button" className="button button-primary" onClick={openCreate}>
                新建绘本角色
              </button>
            }
          />
        ) : null}
        {characters.length > 0 ? (
          <div className="character-grid">
            {characters.map((character) => {
              const refImage = primaryRefImage(character)
              // 优先显示生成的头像，旧角色没有头像时用第一张参考图兜底。
              const avatar = characterRefUrl(character.id, character.avatar || refImage)
              return (
                <article
                  className="character-card"
                  key={character.id}
                >
                  <div className="avatar avatar-large" aria-hidden="true">
                    <span>{character.name_cn.slice(0, 1) || '角'}</span>
                    {avatar ? (
                      <img
                        src={avatar}
                        alt=""
                        onError={(event) => {
                          event.currentTarget.style.display = 'none'
                        }}
                      />
                    ) : null}
                  </div>
                  <div className="character-info">
                    <h3>{character.name_cn}</h3>
                    <p className="character-traits">
                      {character.personality?.trim() || '还没有填写性格 / 特点'}
                    </p>
                    <div className="meta-row">
                      {character.origin_type ? (
                        <Badge tone="muted">
                          {ORIGIN_LABEL[character.origin_type] || character.origin_type}
                        </Badge>
                      ) : null}
                      {refImage ? (
                        <Badge tone="ok">已上传参考图</Badge>
                      ) : (
                        <Badge tone="muted">未上传参考图</Badge>
                      )}
                      {character.voice_id ? (
                        <Badge tone="ok">已生成音色</Badge>
                      ) : character.voice_file ? (
                        <Badge tone="ok">已上传参考音频</Badge>
                      ) : null}
                    </div>
                  </div>
                  <div className="character-actions">
                    <button
                      type="button"
                      className="button button-small"
                      onClick={(event) => {
                        event.stopPropagation()
                        setDetail(character)
                      }}
                    >
                      详情
                    </button>
                    <button
                      type="button"
                      className="button button-small button-danger"
                      disabled={deleting === character.id}
                      onClick={(event) => {
                        event.stopPropagation()
                        void remove(character)
                      }}
                    >
                      {deleting === character.id ? '删除中…' : '删除'}
                    </button>
                  </div>
                </article>
              )
            })}
          </div>
        ) : null}
      </section>

      <CharacterDialog
        open={dialogOpen}
        onClose={() => {
          setDialogOpen(false)
        }}
        onSaved={(saved) => void handleSaved(saved)}
      />

      <CharacterDetailDialog character={detail} styles={styles} onClose={() => setDetail(null)} />
    </div>
  )
}
