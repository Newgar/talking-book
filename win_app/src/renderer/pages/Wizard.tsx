import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import type { Book, Character, TemplateInfo } from '../../shared/types'
import {
  ACCOUNT_UNBOUND_MESSAGE,
  charactersApi,
  generationApi,
  projectsApi,
  settingsApi,
  templatesApi,
  toChineseError,
  toGenerationError
} from '../api/local'
import { ErrorBanner, Loading, PageHeader } from '../components/ui'

const FALLBACK_TEMPLATE: TemplateInfo = {
  id: 'peppa-zoo',
  name: '小猪佩奇动物园（内置）',
  version: 1,
  sha256: '',
  page_template: 'template_clean.docx',
  cover_templates: [],
  style_id: 'default',
  path: ''
}

export function Wizard() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<TemplateInfo[]>([])
  const [characters, setCharacters] = useState<Character[]>([])
  const [selectedCharacters, setSelectedCharacters] = useState<string[]>([])
  const [templateId, setTemplateId] = useState('')
  const [titleCn, setTitleCn] = useState('')
  const [titleEn, setTitleEn] = useState('')
  const [pageCount, setPageCount] = useState(12)
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [warning, setWarning] = useState('')
  const [createdBook, setCreatedBook] = useState<Book | null>(null)
  const [outlineTheme, setOutlineTheme] = useState('')
  const [outlineLoading, setOutlineLoading] = useState(false)
  const [outlineError, setOutlineError] = useState('')
  const [registered, setRegistered] = useState<boolean | null>(null)

  useEffect(() => {
    let cancelled = false

    async function loadOptions() {
      setLoading(true)
      const [templateResult, characterResult, settingsResult] = await Promise.allSettled([
        templatesApi.list(),
        charactersApi.list(),
        settingsApi.get()
      ])
      if (cancelled) return

      let available: TemplateInfo[] = []
      if (templateResult.status === 'fulfilled' && templateResult.value.length > 0) {
        available = templateResult.value
      } else {
        available = [FALLBACK_TEMPLATE]
        setWarning('模板列表读取失败，已回落到内置模板「小猪佩奇动物园」。')
      }
      setTemplates(available)

      const preferred =
        settingsResult.status === 'fulfilled' ? settingsResult.value.default_template : ''
      setRegistered(
        settingsResult.status === 'fulfilled' ? settingsResult.value.registered !== false : null
      )
      setTemplateId(
        available.some((template) => template.id === preferred) ? preferred : available[0].id
      )

      if (characterResult.status === 'fulfilled') {
        setCharacters(characterResult.value)
      } else {
        setWarning((current) =>
          current
            ? `${current} 角色库读取失败，将使用默认角色。`
            : '角色库读取失败，创建时将使用默认角色佩奇。'
        )
      }
      setLoading(false)
    }

    void loadOptions()
    return () => {
      cancelled = true
    }
  }, [])

  function toggleCharacter(id: string) {
    setSelectedCharacters((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id]
    )
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    if (!titleCn.trim()) {
      setError('请填写中文标题')
      return
    }
    if (!Number.isInteger(pageCount) || pageCount < 3 || pageCount > 30) {
      setError('页数必须是 3–30 之间的整数')
      return
    }
    if (!templateId) {
      setError('请选择模板')
      return
    }

    const template = templates.find((item) => item.id === templateId)
    const chosenCharacters = characters
      .filter((character) => selectedCharacters.includes(character.id))
      .map((character) => ({
        id: character.id,
        name_cn: character.name_cn,
        name_en: character.name_en
      }))

    setSubmitting(true)
    try {
      const book = await projectsApi.create({
        title_cn: titleCn.trim(),
        title_en: titleEn.trim(),
        page_count: pageCount,
        template_id: templateId,
        template_version: template?.version ?? 1,
        style_id: template?.style_id ?? 'default',
        ...(chosenCharacters.length > 0 ? { characters: chosenCharacters } : {})
      })
      setOutlineTheme(titleCn.trim())
      setOutlineError('')
      setCreatedBook(book)
    } catch (submitError) {
      setError(toChineseError(submitError))
    } finally {
      setSubmitting(false)
    }
  }

  async function generateOutline() {
    if (!createdBook) return
    setOutlineError('')
    if (registered === false) {
      setOutlineError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }
    if (!outlineTheme.trim()) {
      setOutlineError('请填写故事主题')
      return
    }
    setOutlineLoading(true)
    try {
      const characterIds = createdBook.characters.map((character) => character.id)
      await generationApi.outline(createdBook.meta.id, {
        theme: outlineTheme.trim(),
        page_count: createdBook.meta.page_count,
        ...(characterIds.length > 0 ? { character_ids: characterIds } : {}),
        style: createdBook.style
      })
      navigate(`/books/${createdBook.meta.id}`)
    } catch (outlineFailure) {
      setOutlineError(toGenerationError(outlineFailure))
    } finally {
      setOutlineLoading(false)
    }
  }

  if (createdBook) {
    const characterNames = createdBook.characters
      .map((character) => character.name_cn)
      .filter(Boolean)
      .join('、')
    return (
      <div className="page">
        <PageHeader
          title="生成故事大纲"
          description={`《${createdBook.meta.title_cn || '未命名绘本'}》已创建。先让 AI 按主题填好每页的单词与台词，再进入编辑器微调。`}
        />

        {outlineError ? <ErrorBanner message={outlineError} /> : null}

        <form
          className="wizard"
          onSubmit={(event) => {
            event.preventDefault()
            void generateOutline()
          }}
        >
          <section className="panel">
            <h2>故事主题</h2>
            <p className="muted">
              主题越具体，生成内容越贴合。例如「佩奇和家人去动物园认识大象和长颈鹿」。
            </p>
            <label className="field">
              <span>主题 *</span>
              <input
                value={outlineTheme}
                maxLength={200}
                placeholder="例如：佩奇去动物园认识新朋友"
                disabled={outlineLoading}
                onChange={(event) => setOutlineTheme(event.target.value)}
              />
            </label>
            <p className="muted small">
              将生成 {createdBook.meta.page_count} 页 · 模板 {createdBook.meta.template_id}
              {characterNames ? ` · 角色 ${characterNames}` : ''}
            </p>
            {outlineLoading ? (
              <Loading label="正在生成故事大纲，通常需要 10–60 秒，请勿关闭窗口…" />
            ) : null}
          </section>

          <div className="form-actions">
            <button
              type="button"
              className="button"
              disabled={outlineLoading}
              onClick={() => navigate(`/books/${createdBook.meta.id}`)}
            >
              跳过，稍后手动填写
            </button>
            <button type="submit" className="button button-primary" disabled={outlineLoading}>
              {outlineLoading ? '生成中…' : '生成故事大纲'}
            </button>
          </div>
        </form>
      </div>
    )
  }

  return (
    <div className="page">
      <PageHeader
        title="新建绘本"
        description="先确定标题、页数和模板。创建后可进入编辑器逐页填写单词与台词。"
        actions={
          <Link to="/books" className="button">
            返回列表
          </Link>
        }
      />

      {error ? <ErrorBanner message={error} /> : null}
      {warning ? (
        <div className="banner banner-notice" role="status">
          {warning}
        </div>
      ) : null}

      {loading ? (
        <Loading label="正在读取模板与角色库…" />
      ) : (
        <form className="wizard" onSubmit={submit}>
          <section className="panel">
            <h2>基本信息</h2>
            <div className="form-grid">
              <label className="field">
                <span>中文标题 *</span>
                <input
                  value={titleCn}
                  maxLength={200}
                  placeholder="例如：佩奇去动物园"
                  onChange={(event) => setTitleCn(event.target.value)}
                />
              </label>
              <label className="field">
                <span>英文标题</span>
                <input
                  value={titleEn}
                  maxLength={200}
                  placeholder="例如：Peppa Goes to the Zoo"
                  onChange={(event) => setTitleEn(event.target.value)}
                />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>页数</h2>
            <p className="muted">支持 3–30 页；页数创建后仍可在编辑器中调整。</p>
            <div className="page-count-row">
              <input
                type="range"
                min={3}
                max={30}
                value={pageCount}
                aria-label="页数滑块"
                onChange={(event) => setPageCount(Number(event.target.value))}
              />
              <input
                type="number"
                min={3}
                max={30}
                value={pageCount}
                aria-label="页数"
                className="number-input"
                onChange={(event) => setPageCount(Number(event.target.value))}
              />
              <span className="muted">页</span>
            </div>
          </section>

          <section className="panel">
            <h2>模板</h2>
            <p className="muted">模板决定 docx 版式与字体样式，导出时使用。</p>
            <div className="template-grid">
              {templates.map((template) => (
                <label
                  key={template.id}
                  className={`template-card${templateId === template.id ? ' selected' : ''}`}
                >
                  <input
                    type="radio"
                    name="template"
                    value={template.id}
                    checked={templateId === template.id}
                    onChange={() => setTemplateId(template.id)}
                  />
                  <strong>{template.name}</strong>
                  <small>模板 ID：{template.id}</small>
                  <small>{template.page_template || 'template_clean.docx'}</small>
                  {template.path ? <small className="path-text">{template.path}</small> : null}
                </label>
              ))}
            </div>
          </section>

          <section className="panel">
            <h2>角色</h2>
            <p className="muted">
              不选时使用默认角色佩奇。角色可在「角色库」中维护，后续接入参考音频。
            </p>
            {characters.length === 0 ? (
              <p className="muted">角色库为空，本次创建将使用默认角色。</p>
            ) : (
              <div className="chip-grid">
                {characters.map((character) => (
                  <label
                    key={character.id}
                    className={`chip${
                      selectedCharacters.includes(character.id) ? ' selected' : ''
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={selectedCharacters.includes(character.id)}
                      onChange={() => toggleCharacter(character.id)}
                    />
                    <span>
                      <strong>{character.name_cn}</strong>
                      <small>{character.name_en}</small>
                    </span>
                  </label>
                ))}
              </div>
            )}
          </section>

          <div className="form-actions">
            <Link to="/books" className="button">
              取消
            </Link>
            <button type="submit" className="button button-primary" disabled={submitting}>
              {submitting ? '创建中…' : '创建绘本'}
            </button>
          </div>
        </form>
      )}
    </div>
  )
}
