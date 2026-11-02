import { useCallback, useEffect, useState, type FormEvent } from 'react'
import type { Character } from '../../shared/types'
import { characterRefUrl, charactersApi, primaryRefImage, toChineseError } from '../api/local'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Loading,
  NoticeBanner,
  PageHeader
} from '../components/ui'

export function Characters() {
  const [characters, setCharacters] = useState<Character[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [nameCn, setNameCn] = useState('')
  const [nameEn, setNameEn] = useState('')
  const [creating, setCreating] = useState(false)
  const [deleting, setDeleting] = useState('')
  const [uploading, setUploading] = useState('')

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

  async function create(event: FormEvent) {
    event.preventDefault()
    setError('')
    setNotice('')
    if (!nameCn.trim() || !nameEn.trim()) {
      setError('请填写中文名和英文名')
      return
    }
    setCreating(true)
    try {
      const created = await charactersApi.create({
        name_cn: nameCn.trim(),
        name_en: nameEn.trim()
      })
      setCharacters((current) => [...current, created])
      setNameCn('')
      setNameEn('')
      setNotice(`已创建角色「${created.name_cn}」（ID：${created.id}）`)
    } catch (createError) {
      setError(toChineseError(createError))
    } finally {
      setCreating(false)
    }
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

  async function uploadRef(character: Character, file: File) {
    setUploading(character.id)
    setError('')
    setNotice('')
    try {
      const updated = await charactersApi.uploadRef(character.id, file)
      setCharacters((current) =>
        current.map((item) => (item.id === updated.id ? updated : item))
      )
      setNotice(`已更新「${updated.name_cn}」的参考图，生图时会用它保持角色一致。`)
    } catch (uploadError) {
      setError(toChineseError(uploadError))
    } finally {
      setUploading('')
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="角色库"
        description="角色 ID 由英文名自动生成，用于绘本页面与后续的参考图、参考音频。"
        actions={
          <button type="button" className="button" onClick={() => void load()} disabled={loading}>
            刷新
          </button>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}

      <div className="split-layout">
        <section className="panel">
          <h2>新建角色</h2>
          <form onSubmit={create} className="stack">
            <label className="field">
              <span>中文名 *</span>
              <input
                value={nameCn}
                maxLength={100}
                placeholder="例如：佩奇"
                onChange={(event) => setNameCn(event.target.value)}
              />
            </label>
            <label className="field">
              <span>英文名 *</span>
              <input
                value={nameEn}
                maxLength={100}
                placeholder="例如：Peppa"
                onChange={(event) => setNameEn(event.target.value)}
              />
            </label>
            <p className="muted small">角色 ID 使用英文名的小写形式，例如 peppa。</p>
            <button type="submit" className="button button-primary" disabled={creating}>
              {creating ? '创建中…' : '创建角色'}
            </button>
          </form>
        </section>

        <section className="panel">
          <h2>全部角色</h2>
          {loading ? <Loading label="正在读取角色库…" /> : null}
          {!loading && characters.length === 0 ? (
            <EmptyState
              icon="🎭"
              title="角色库还是空的"
              description="在左侧填写中英文名，即可创建第一个角色。"
            />
          ) : null}
          {characters.length > 0 ? (
            <div className="character-list">
              {characters.map((character) => {
                const refImage = primaryRefImage(character)
                const refUrl =
                  typeof window !== 'undefined' && window.api
                    ? characterRefUrl(character.id, refImage)
                    : ''
                return (
                  <article className="character-card" key={character.id}>
                    <div className="avatar" aria-hidden="true">
                      <span>{character.name_cn.slice(0, 1) || '角'}</span>
                      {refUrl ? (
                        <img
                          src={refUrl}
                          alt={`${character.name_cn}参考图`}
                          onError={(event) => {
                            event.currentTarget.style.display = 'none'
                          }}
                        />
                      ) : null}
                    </div>
                    <div className="character-info">
                      <h3>{character.name_cn}</h3>
                      <p className="muted">{character.name_en}</p>
                      <div className="meta-row">
                        <code>{character.id}</code>
                        {character.voice_file ? (
                          <Badge tone="ok">已上传参考音频</Badge>
                        ) : (
                          <Badge tone="muted">未上传参考音频</Badge>
                        )}
                        {refImage ? (
                          <Badge tone="ok">已上传参考图</Badge>
                        ) : (
                          <Badge tone="muted">未上传参考图</Badge>
                        )}
                        <span className="muted small">
                          {character.created_at?.slice(0, 10) || '—'}
                        </span>
                      </div>
                    </div>
                    <label
                      className={`button button-small${
                        uploading === character.id ? ' disabled' : ''
                      }`}
                      title="上传一张角色参考图，生图时用于保持角色一致"
                    >
                      {uploading === character.id
                        ? '上传中…'
                        : refImage
                          ? '更换参考图'
                          : '上传参考图'}
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        hidden
                        disabled={uploading !== '' || deleting === character.id}
                        onChange={(event) => {
                          const file = event.target.files?.[0]
                          event.target.value = ''
                          if (file) void uploadRef(character, file)
                        }}
                      />
                    </label>
                    <button
                      type="button"
                      className="button button-small button-danger"
                      disabled={deleting === character.id || uploading !== ''}
                      onClick={() => void remove(character)}
                    >
                      {deleting === character.id ? '删除中…' : '删除'}
                    </button>
                  </article>
                )
              })}
            </div>
          ) : null}
        </section>
      </div>
    </div>
  )
}
