import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import type { ArtStyle, Book, Character, TemplateInfo } from '../../shared/types'
import {
  ACCOUNT_UNBOUND_MESSAGE,
  characterRefUrl,
  charactersApi,
  generationApi,
  localAssetUrl,
  primaryRefImage,
  projectsApi,
  settingsApi,
  stylesApi,
  templatesApi,
  toChineseError,
  toGenerationError
} from '../api/local'
import { CharacterDialog } from '../components/CharacterDialog'
import { ErrorBanner, Loading, Modal, PageHeader } from '../components/ui'
import {
  MAX_SELECTED_CHARACTERS,
  addCharacters,
  toggleCharacterSelection,
  validateSelectedCharacters
} from '../lib/characterSelection'
import {
  THEME_MAX_LENGTH,
  buildCoverUpdatePayload,
  buildOutlinePayload,
  buildProjectPayload,
  validateTheme
} from '../lib/createBook'
import { visibleTemplates } from '../lib/templates'

/** 后端不可达时的兜底模板；不展示任何模板文件名或磁盘路径。 */
const FALLBACK_TEMPLATE: TemplateInfo = {
  id: 'peppa-zoo',
  name: '中英单词绘本',
  version: 1,
  sha256: '',
  page_template: '',
  cover_templates: [],
  style_id: 'default'
}

/** 画风接口不可达时的兜底：默认 3D。 */
const FALLBACK_ART_STYLE: ArtStyle = {
  id: '3d',
  name: '3D',
  prompt: '3D cartoon character, soft shading, clean render'
}

type Step = 'template' | 'info' | 'characters' | 'pages'

const STEPS: { key: Step; title: string }[] = [
  { key: 'template', title: '选择模板' },
  { key: 'info', title: '基本信息' },
  { key: 'characters', title: '选择角色' },
  { key: 'pages', title: '分页卡片' }
]

export function Wizard() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<TemplateInfo[]>([])
  const [styles, setStyles] = useState<ArtStyle[]>([FALLBACK_ART_STYLE])
  const [artStyleId, setArtStyleId] = useState(FALLBACK_ART_STYLE.id)
  const [characters, setCharacters] = useState<Character[]>([])
  const [selectedCharacters, setSelectedCharacters] = useState<string[]>([])
  const [characterNotice, setCharacterNotice] = useState('')
  const [characterDialogOpen, setCharacterDialogOpen] = useState(false)
  /** 角色卡片旁的「+」浮层。 */
  const [characterPickerOpen, setCharacterPickerOpen] = useState(false)
  const [libraryOpen, setLibraryOpen] = useState(false)
  const [librarySelection, setLibrarySelection] = useState<string[]>([])
  const [libraryNotice, setLibraryNotice] = useState('')
  const addTileRef = useRef<HTMLDivElement>(null)
  const [templateId, setTemplateId] = useState('')
  const [theme, setTheme] = useState('')
  const [pageCount, setPageCount] = useState(12)
  const [step, setStep] = useState<Step>('template')
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [savingCover, setSavingCover] = useState(false)
  const [error, setError] = useState('')
  const [warning, setWarning] = useState('')
  const [createdBook, setCreatedBook] = useState<Book | null>(null)
  const [coverTitleCn, setCoverTitleCn] = useState('')
  const [coverTitleEn, setCoverTitleEn] = useState('')
  const [coverVisualDescription, setCoverVisualDescription] = useState('')
  const [registered, setRegistered] = useState<boolean | null>(null)

  useEffect(() => {
    let cancelled = false

    async function loadOptions() {
      setLoading(true)
      const [templateResult, characterResult, settingsResult, styleResult] =
        await Promise.allSettled([
          templatesApi.list(),
          charactersApi.list(),
          settingsApi.get(),
          stylesApi.list()
        ])
      if (cancelled) return

      let available: TemplateInfo[] = []
      if (templateResult.status === 'fulfilled' && templateResult.value.length > 0) {
        // 兜底过滤：后端已剔除 clean 模板与 path，这里再挡一层。
        available = visibleTemplates(templateResult.value)
      } else {
        available = [FALLBACK_TEMPLATE]
        setWarning('模板列表读取失败，已回落到内置模板「中英单词绘本」。')
      }
      setTemplates(available)

      const preferred =
        settingsResult.status === 'fulfilled' ? settingsResult.value.default_template : ''
      setRegistered(
        settingsResult.status === 'fulfilled' ? settingsResult.value.registered !== false : null
      )
      setTemplateId(
        available.some((template) => template.id === preferred)
          ? preferred
          : available[0]?.id || ''
      )

      let availableStyles: ArtStyle[] = []
      if (styleResult.status === 'fulfilled') {
        availableStyles = styleResult.value.filter((style) => style.id && style.name)
      }
      if (availableStyles.length === 0) {
        availableStyles = [FALLBACK_ART_STYLE]
        setWarning((current) =>
          current
            ? `${current} 画风列表读取失败，已回落到 3D。`
            : '画风列表读取失败，已回落到 3D。'
        )
      }
      setStyles(availableStyles)
      setArtStyleId(
        availableStyles.some((style) => style.id === FALLBACK_ART_STYLE.id)
          ? FALLBACK_ART_STYLE.id
          : availableStyles[0].id
      )

      if (characterResult.status === 'fulfilled') {
        setCharacters(characterResult.value)
      } else {
        setWarning((current) =>
          current
            ? `${current} 绘本角色库读取失败。`
            : '绘本角色库读取失败，请稍后刷新或新建绘本角色。'
        )
      }
      // 不再提供默认角色：必须由用户明确选择 1–5 个。
      setSelectedCharacters([])
      setLoading(false)
    }

    void loadOptions()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!characterPickerOpen) return
    function handlePointerDown(event: PointerEvent) {
      if (!addTileRef.current?.contains(event.target as Node)) {
        setCharacterPickerOpen(false)
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setCharacterPickerOpen(false)
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [characterPickerOpen])

  function toggleCharacter(id: string) {
    // 项目创建后角色已固定；重试只重新生成大纲。
    if (createdBook) return
    const result = toggleCharacterSelection(selectedCharacters, id)
    setSelectedCharacters(result.selected)
    setCharacterNotice(result.message)
    if (!result.message) setError('')
  }

  function handleCharacterSaved(saved: Character) {
    setCharacters((current) => [...current.filter((item) => item.id !== saved.id), saved])
    const result = toggleCharacterSelection(selectedCharacters, saved.id)
    setSelectedCharacters(result.selected)
    setCharacterNotice(
      result.message ||
        (result.added ? `已选择新角色「${saved.name_cn}」` : `已创建角色「${saved.name_cn}」`)
    )
    setCharacterDialogOpen(false)
    setCharacterPickerOpen(false)
  }

  function openLibraryPicker() {
    setCharacterPickerOpen(false)
    if (characters.length === 0) return
    setLibrarySelection(selectedCharacters)
    setLibraryNotice('')
    setLibraryOpen(true)
  }

  function toggleLibraryCharacter(id: string) {
    // 已在绘本中选中的角色固定打勾，只能通过卡片上的「×」移除。
    if (selectedCharacters.includes(id)) return
    const result = toggleCharacterSelection(librarySelection, id)
    setLibrarySelection(result.selected)
    setLibraryNotice(result.message)
  }

  function confirmLibrarySelection() {
    if (characters.length === 0) {
      setLibraryNotice('绘本角色库为空，请先新建绘本角色。')
      return
    }
    const result = addCharacters(selectedCharacters, librarySelection, MAX_SELECTED_CHARACTERS)
    setSelectedCharacters(result.selected)
    if (result.rejected.length > 0) {
      const message =
        result.added.length > 0
          ? `已添加 ${result.added.length} 个角色；最多只能选择 ${MAX_SELECTED_CHARACTERS} 个角色，另有 ${result.rejected.length} 个未加入`
          : `最多只能选择 ${MAX_SELECTED_CHARACTERS} 个角色`
      setLibraryNotice(message)
      setCharacterNotice(message)
      return
    }
    setCharacterNotice(result.added.length > 0 ? `已添加 ${result.added.length} 个角色` : '')
    setLibraryNotice('')
    setLibraryOpen(false)
  }

  function goNext() {
    setError('')
    if (step === 'template') {
      if (!templateId) {
        setError('请选择模板')
        return
      }
      setStep('info')
      return
    }
    if (step === 'info') {
      const themeError = validateTheme(theme)
      if (themeError) {
        setError(themeError)
        return
      }
      if (!Number.isInteger(pageCount) || pageCount < 3 || pageCount > 30) {
        setError('页数必须是 3–30 之间的整数')
        return
      }
      setStep('characters')
    }
  }

  function goBack() {
    setError('')
    setStep((current) => {
      const index = STEPS.findIndex((item) => item.key === current)
      return STEPS[Math.max(0, index - 1)].key
    })
  }

  /** 第三步：创建项目并立即生成大纲；已创建时只重试大纲。 */
  async function generateOutline() {
    if (submitting) return
    setError('')

    const themeError = validateTheme(theme)
    if (themeError) {
      setError(themeError)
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
    const chosenArtStyle = styles.find((style) => style.id === artStyleId)
    if (!chosenArtStyle) {
      setError('请选择插画风格')
      return
    }
    const selectionError = validateSelectedCharacters(selectedCharacters)
    if (selectionError) {
      setError(selectionError)
      return
    }
    if (registered === false) {
      setError(ACCOUNT_UNBOUND_MESSAGE)
      return
    }

    const template = templates.find((item) => item.id === templateId)
    const chosenCharacters = characters
      .filter((character) => selectedCharacters.includes(character.id))
      .map((character) => ({
        id: character.id,
        name_cn: character.name_cn,
        name_en: character.name_en || ''
      }))

    setSubmitting(true)
    try {
      let book = createdBook
      if (!book) {
        book = await projectsApi.create(
          buildProjectPayload({
            theme,
            pageCount,
            templateId,
            templateVersion: template?.version ?? 1,
            styleId: template?.style_id ?? 'default',
            artStyle: chosenArtStyle,
            characters: chosenCharacters
          })
        )
        // 先落状态：大纲失败后重试不再重复创建项目。
        setCreatedBook(book)
      }

      const outlined = await generationApi.outline(
        book.meta.id,
        buildOutlinePayload({
          theme,
          pageCount: book.meta.page_count || pageCount,
          characterIds: book.characters.map((character) => character.id)
        })
      )
      setCreatedBook(outlined)
      setCoverTitleCn(outlined.meta.title_cn || '')
      setCoverTitleEn(outlined.meta.title_en || '')
      setCoverVisualDescription(outlined.cover?.visual_description || '')
      setStep('pages')
    } catch (outlineFailure) {
      setError(toGenerationError(outlineFailure))
    } finally {
      setSubmitting(false)
    }
  }

  /** 第四步：保存封面改动后进入编辑器。 */
  async function saveAndEdit() {
    if (!createdBook || savingCover) return
    setError('')
    const payload = buildCoverUpdatePayload(
      {
        titleCn: createdBook.meta.title_cn || '',
        titleEn: createdBook.meta.title_en || '',
        visualDescription: createdBook.cover?.visual_description || ''
      },
      {
        titleCn: coverTitleCn,
        titleEn: coverTitleEn,
        visualDescription: coverVisualDescription
      }
    )
    if (!payload) {
      navigate(`/books/${createdBook.meta.id}`)
      return
    }

    setSavingCover(true)
    try {
      const updated = await projectsApi.updateCover(createdBook.meta.id, payload)
      setCreatedBook(updated)
      navigate(`/books/${updated.meta.id}`)
    } catch (saveFailure) {
      setError(toChineseError(saveFailure))
    } finally {
      setSavingCover(false)
    }
  }

  const selectedNames = characters
    .filter((character) => selectedCharacters.includes(character.id))
    .map((character) => character.name_cn)
    .filter(Boolean)

  function characterName(characterId: string): string {
    return (
      createdBook?.characters.find((character) => character.id === characterId)?.name_cn ||
      characterId
    )
  }

  const coverCharacterNames = (createdBook?.cover?.character_ids ?? [])
    .map(characterName)
    .filter(Boolean)
    .join('、')

  const coverImage =
    createdBook?.cover?.image && typeof window !== 'undefined' && window.api
      ? localAssetUrl(createdBook.meta.id, createdBook.cover.image)
      : ''

  function renderCharacterPicker(locked = false) {
    const selectedItems = selectedCharacters
      .map((id) => characters.find((character) => character.id === id))
      .filter((character): character is Character => Boolean(character))

    return (
      <div className="stack">
        <div className="character-selection-grid">
          {selectedItems.map((character) => {
            const avatar = characterRefUrl(
              character.id,
              character.avatar || primaryRefImage(character)
            )
            return (
              <article className="character-selected-card" key={character.id}>
                {locked ? null : (
                  <button
                    type="button"
                    className="character-remove-button"
                    aria-label="移除角色"
                    title="移除角色"
                    onClick={() => toggleCharacter(character.id)}
                  >
                    ×
                  </button>
                )}
                <div className="character-selected-avatar" aria-hidden="true">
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
                <strong className="character-selected-name" title={character.name_cn}>
                  {character.name_cn || '未命名角色'}
                </strong>
                <small
                  className="character-selected-traits"
                  title={character.personality?.trim() || '未填写性格'}
                >
                  {character.personality?.trim() || '未填写性格'}
                </small>
              </article>
            )
          })}

          {!locked && selectedCharacters.length < MAX_SELECTED_CHARACTERS ? (
            <div className="character-add-wrap" ref={addTileRef}>
              <button
                type="button"
                className="character-add-tile"
                aria-label="添加角色"
                aria-haspopup="menu"
                aria-expanded={characterPickerOpen}
                onClick={() => setCharacterPickerOpen((current) => !current)}
              >
                <span aria-hidden="true">+</span>
              </button>
              {characterPickerOpen ? (
                <div className="character-add-popover" role="menu" aria-label="添加角色">
                  <button
                    type="button"
                    role="menuitem"
                    className="button button-small"
                    disabled={characters.length === 0}
                    title={
                      characters.length === 0 ? '绘本角色库为空，请先新建绘本角色' : undefined
                    }
                    onClick={openLibraryPicker}
                  >
                    从库中选
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="button button-small"
                    onClick={() => {
                      setCharacterPickerOpen(false)
                      setCharacterDialogOpen(true)
                    }}
                  >
                    新建绘本角色
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>

        <p className="muted small character-selection-count">
          已选择 {selectedCharacters.length} / {MAX_SELECTED_CHARACTERS} 个角色
        </p>

        {selectedCharacters.length === 0 ? (
          <p className="muted small">请至少选择一个角色</p>
        ) : null}
        {characterNotice ? (
          <p className="banner banner-notice" role="status">
            {characterNotice}
          </p>
        ) : null}
      </div>
    )
  }

  const stepIndex = STEPS.findIndex((item) => item.key === step)
  const nextDisabled =
    step === 'template'
      ? !templateId
      : step === 'info'
        ? !theme.trim()
        : step === 'characters'
          ? submitting || selectedCharacters.length < 1
          : false

  return (
    <div className="page">
      <PageHeader
        title="新建绘本"
        description="按步骤确定模板、故事主题与角色；生成大纲后会自动得到标题、封面与分页内容。"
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
        <Loading label="正在读取模板与绘本角色库…" />
      ) : (
        <form className="wizard" onSubmit={(event) => event.preventDefault()}>
          <div className="wizard-steps" aria-label="新建绘本步骤">
            {STEPS.map((item, index) => (
              <div
                key={item.key}
                className={`wizard-step${item.key === step ? ' active' : ''}${
                  index < stepIndex ? ' done' : ''
                }`}
                aria-current={item.key === step ? 'step' : undefined}
              >
                <span className="wizard-step-index">{index + 1}</span>
                <span>{item.title}</span>
              </div>
            ))}
          </div>

          {step === 'template' ? (
            <section className="panel">
              <h2>模板</h2>
              <p className="muted">模板决定 docx 版式与字体样式，导出时使用。</p>
              {templates.length === 0 ? (
                <p className="muted">暂无可用模板，请先到设置页检查模板目录。</p>
              ) : (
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
                    </label>
                  ))}
                </div>
              )}
            </section>
          ) : null}

          {step === 'info' ? (
            <>
              <section className="panel">
                <h2>故事主题 *</h2>
                <p className="muted">
                  写清楚角色、地点和情节，AI 会据此生成标题、封面与每页的单词和台词。
                </p>
                <label className="field">
                  <textarea
                    value={theme}
                    maxLength={THEME_MAX_LENGTH}
                    rows={5}
                    placeholder="例如：佩奇和家人去动物园认识大象和长颈鹿，乔治第一次看到长颈鹿很兴奋"
                    onChange={(event) => setTheme(event.target.value)}
                  />
                  <span className="muted small">
                    {theme.trim().length} / {THEME_MAX_LENGTH} 字（至少 20 字）
                  </span>
                </label>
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
                <h2>插画风格</h2>
                <p className="muted">画风会写入绘本，整本插图与大模型改写都按这个风格生成。</p>
                <label className="field">
                  <span>插画风格</span>
                  <select
                    value={artStyleId}
                    onChange={(event) => setArtStyleId(event.target.value)}
                  >
                    {styles.map((style) => (
                      <option key={style.id} value={style.id}>
                        {style.name}
                      </option>
                    ))}
                  </select>
                </label>
              </section>
            </>
          ) : null}

          {step === 'characters' ? (
            <section className="panel">
              <h2>角色 *</h2>
              <p className="muted">
                请选择 1–{MAX_SELECTED_CHARACTERS} 个角色；未选择时不能生成大纲。
              </p>
              {createdBook ? (
                <p className="banner banner-notice" role="status">
                  绘本已创建，重试只会重新生成大纲，不会重复创建项目。
                </p>
              ) : null}
              {renderCharacterPicker(Boolean(createdBook))}
              {submitting ? (
                <Loading label="正在生成故事大纲，通常需要 10–60 秒，请勿关闭窗口…" />
              ) : null}
            </section>
          ) : null}

          {step === 'pages' && createdBook ? (
            <>
              <section className="panel">
                <h2>封面</h2>
                <p className="muted">
                  标题与画面描述由 AI 生成，可直接修改；保存后会同步到封面。
                </p>
                <div className="form-grid">
                  <label className="field">
                    <span>中文标题</span>
                    <input
                      value={coverTitleCn}
                      maxLength={200}
                      placeholder="例如：佩奇去动物园"
                      onChange={(event) => setCoverTitleCn(event.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span>英文标题</span>
                    <input
                      value={coverTitleEn}
                      maxLength={200}
                      placeholder="例如：Peppa Goes to the Zoo"
                      onChange={(event) => setCoverTitleEn(event.target.value)}
                    />
                  </label>
                </div>
                <label className="field">
                  <span>画面描述</span>
                  <textarea
                    value={coverVisualDescription}
                    maxLength={2000}
                    rows={3}
                    placeholder="例如：佩奇和乔治站在动物园门口"
                    onChange={(event) => setCoverVisualDescription(event.target.value)}
                  />
                </label>
                <div className="cover-meta">
                  <p className="muted small">
                    封面角色：{coverCharacterNames || '未指定'}
                  </p>
                  <div className="page-thumb cover-thumb">
                    {coverImage ? (
                      <img src={coverImage} alt="绘本封面" />
                    ) : (
                      <div className="thumb-placeholder">
                        <span aria-hidden="true">🖼</span>
                        <small>封面图将在编辑器中生成</small>
                      </div>
                    )}
                  </div>
                </div>
              </section>

              <section className="panel">
                <h2>分页卡片</h2>
                <p className="muted">
                  {createdBook.pages.length > 0
                    ? `共 ${createdBook.pages.length} 页，进入编辑器后可逐页微调单词、台词与插图。`
                    : `共 ${pageCount} 页，进入编辑器后可逐页填写单词、台词与插图。`}
                </p>
                <div className="page-card-grid">
                  {createdBook.pages.length > 0
                    ? createdBook.pages.map((page) => {
                        const names = page.character_ids.map(characterName).filter(Boolean)
                        return (
                          <article className="page-card page-card-preview" key={page.number}>
                            <div className="page-card-header">
                              <span className="page-number">第 {page.number} 页</span>
                            </div>
                            <strong>{page.word_cn || '未填写单词'}</strong>
                            {page.word_en ? <small className="muted">{page.word_en}</small> : null}
                            <p className="muted small">
                              {names.length > 0 ? `角色：${names.join('、')}` : '未指定角色'}
                            </p>
                          </article>
                        )
                      })
                    : Array.from({ length: pageCount }, (_, index) => (
                        <article className="page-card page-card-preview" key={index}>
                          <div className="page-card-header">
                            <span className="page-number">第 {index + 1} 页</span>
                          </div>
                          <p className="muted small">
                            {selectedNames.length > 0
                              ? `角色：${selectedNames.join('、')}`
                              : '未指定角色'}
                          </p>
                        </article>
                      ))}
                </div>
              </section>
            </>
          ) : null}

          <div className="form-actions">
            {step === 'pages' ? null : stepIndex > 0 ? (
              <button type="button" className="button" onClick={goBack}>
                上一步
              </button>
            ) : (
              <Link to="/books" className="button">
                取消
              </Link>
            )}
            {step === 'pages' ? (
              <button
                type="button"
                className="button button-primary"
                disabled={savingCover}
                onClick={() => void saveAndEdit()}
              >
                {savingCover ? '保存中…' : '保存并进入编辑器'}
              </button>
            ) : step === 'characters' ? (
              <button
                type="button"
                className="button button-primary"
                disabled={nextDisabled}
                onClick={() => void generateOutline()}
              >
                {submitting ? '正在生成大纲…' : '生成大纲'}
              </button>
            ) : (
              <button
                type="button"
                className="button button-primary"
                disabled={nextDisabled}
                onClick={goNext}
              >
                下一步
              </button>
            )}
          </div>
          {step === 'characters' && selectedCharacters.length < 1 ? (
            <p className="muted small form-hint">请至少选择一个角色</p>
          ) : null}
        </form>
      )}

      <Modal
        open={libraryOpen}
        title="从绘本角色库中选择"
        description="勾选要加入绘本的角色，最多 5 个；已选角色可在卡片上点「×」移除。"
        onClose={() => setLibraryOpen(false)}
        footer={
          <div className="inline-actions library-modal-actions">
            <button type="button" className="button" onClick={() => setLibraryOpen(false)}>
              取消
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={characters.length === 0}
              onClick={confirmLibrarySelection}
            >
              确认选择
            </button>
          </div>
        }
      >
        {libraryNotice ? (
          <p className="banner banner-notice" role="status">
            {libraryNotice}
          </p>
        ) : null}
        {characters.length === 0 ? (
          <p className="muted">绘本角色库为空，请先新建绘本角色。</p>
        ) : (
          <div className="character-library-grid">
            {characters.map((character) => {
              const checked = librarySelection.includes(character.id)
              const locked = selectedCharacters.includes(character.id)
              const avatar = characterRefUrl(
                character.id,
                character.avatar || primaryRefImage(character)
              )
              return (
                <label
                  key={character.id}
                  className={`character-library-option${checked ? ' selected' : ''}${
                    locked ? ' locked' : ''
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={locked}
                    onChange={() => toggleLibraryCharacter(character.id)}
                  />
                  <span className="character-library-avatar" aria-hidden="true">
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
                  </span>
                  <span className="character-library-info">
                    <strong>{character.name_cn || '未命名角色'}</strong>
                    <small>{character.personality?.trim() || '未填写性格'}</small>
                  </span>
                </label>
              )
            })}
          </div>
        )}
      </Modal>

      <CharacterDialog
        open={characterDialogOpen}
        character={null}
        onClose={() => setCharacterDialogOpen(false)}
        onSaved={handleCharacterSaved}
      />
    </div>
  )
}
