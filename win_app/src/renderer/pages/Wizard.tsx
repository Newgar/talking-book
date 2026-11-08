import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import type { ArtStyle, Book, Character, TemplateInfo } from '../../shared/types'
import {
  ACCOUNT_UNBOUND_MESSAGE,
  characterRefUrl,
  charactersApi,
  generationApi,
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
import { visibleTemplates } from '../lib/templates'

/** 后端不可达时的兜底模板；不展示任何模板文件名或磁盘路径。 */
const FALLBACK_TEMPLATE: TemplateInfo = {
  id: 'peppa-zoo',
  name: '小猪佩奇动物园（内置）',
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

type Step = 'info' | 'template' | 'characters' | 'pages'

const STEPS: { key: Step; title: string }[] = [
  { key: 'info', title: '基本信息' },
  { key: 'template', title: '选择模板' },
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
  const [titleCn, setTitleCn] = useState('')
  const [titleEn, setTitleEn] = useState('')
  const [pageCount, setPageCount] = useState(12)
  const [step, setStep] = useState<Step>('info')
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
        setWarning('模板列表读取失败，已回落到内置模板「小猪佩奇动物园」。')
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
    if (step === 'info') {
      if (!titleCn.trim()) {
        setError('请填写中文标题')
        return
      }
      if (!Number.isInteger(pageCount) || pageCount < 3 || pageCount > 30) {
        setError('页数必须是 3–30 之间的整数')
        return
      }
      setStep('template')
      return
    }
    if (step === 'template') {
      if (!templateId) {
        setError('请选择模板')
        return
      }
      setStep('characters')
      return
    }
    if (step === 'characters') {
      const message = validateSelectedCharacters(selectedCharacters)
      if (message) {
        setError(message)
        return
      }
      setStep('pages')
    }
  }

  function goBack() {
    setError('')
    setStep((current) => {
      const index = STEPS.findIndex((item) => item.key === current)
      return STEPS[Math.max(0, index - 1)].key
    })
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
    const selectionError = validateSelectedCharacters(selectedCharacters)
    if (selectionError) {
      setError(selectionError)
      return
    }

    const template = templates.find((item) => item.id === templateId)
    const chosenArtStyle = styles.find((style) => style.id === artStyleId) ?? FALLBACK_ART_STYLE
    const chosenCharacters = characters
      .filter((character) => selectedCharacters.includes(character.id))
      .map((character) => ({
        id: character.id,
        name_cn: character.name_cn,
        name_en: character.name_en || ''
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
        art_style: {
          id: chosenArtStyle.id,
          name: chosenArtStyle.name,
          prompt: chosenArtStyle.prompt ?? ''
        },
        characters: chosenCharacters
      })
      setOutlineTheme(book.meta.theme || titleCn.trim())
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
        ...(characterIds.length > 0 ? { character_ids: characterIds } : {})
      })
      navigate(`/books/${createdBook.meta.id}`)
    } catch (outlineFailure) {
      setOutlineError(toGenerationError(outlineFailure))
    } finally {
      setOutlineLoading(false)
    }
  }

  const selectedNames = characters
    .filter((character) => selectedCharacters.includes(character.id))
    .map((character) => character.name_cn)
    .filter(Boolean)

  function renderCharacterPicker() {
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
                <button
                  type="button"
                  className="character-remove-button"
                  aria-label="移除角色"
                  title="移除角色"
                  onClick={() => toggleCharacter(character.id)}
                >
                  ×
                </button>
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

          {selectedCharacters.length < MAX_SELECTED_CHARACTERS ? (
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
              {createdBook.meta.art_style?.name
                ? ` · 画风 ${createdBook.meta.art_style.name}`
                : ''}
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

  const stepIndex = STEPS.findIndex((item) => item.key === step)
  const nextDisabled =
    step === 'info'
      ? !titleCn.trim()
      : step === 'template'
        ? !templateId
        : step === 'characters'
          ? selectedCharacters.length < 1
          : false

  return (
    <div className="page">
      <PageHeader
        title="新建绘本"
        description="按步骤确定标题、页数、模板与角色。角色至少 1 个、最多 5 个。"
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
        <form className="wizard" onSubmit={submit}>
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

          {step === 'info' ? (
            <>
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
                <p className="muted small">
                  {styles.find((style) => style.id === artStyleId)?.prompt || '默认 3D 卡通风格'}
                </p>
              </section>
            </>
          ) : null}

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
                      <small>模板 ID：{template.id}</small>
                    </label>
                  ))}
                </div>
              )}
            </section>
          ) : null}

          {step === 'characters' ? (
            <section className="panel">
              <h2>角色 *</h2>
              <p className="muted">
                请选择 1–{MAX_SELECTED_CHARACTERS} 个角色；未选择时不能进入下一步。
              </p>
              {renderCharacterPicker()}
            </section>
          ) : null}

          {step === 'pages' ? (
            <>
              <section className="panel">
                <h2>角色（可多选，1–5 个）</h2>
                <p className="muted">
                  与上一步是同一份选择；在这里仍可增减，但必须保持 1–5 个。
                </p>
                {renderCharacterPicker()}
              </section>

              <section className="panel">
                <h2>分页卡片</h2>
                <p className="muted">
                  共 {pageCount} 页。创建后可在编辑器里逐页填写单词、台词与插图。
                </p>
                <div className="page-card-grid">
                  {Array.from({ length: pageCount }, (_, index) => (
                    <article className="page-card page-card-preview" key={index}>
                      <div className="page-card-header">
                        <span className="page-number">第 {index + 1} 页</span>
                      </div>
                      <p className="muted small">
                        {selectedNames.length > 0
                          ? `角色：${selectedNames.join('、')}`
                          : '请先选择角色'}
                      </p>
                    </article>
                  ))}
                </div>
              </section>
            </>
          ) : null}

          <div className="form-actions">
            {stepIndex > 0 ? (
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
                type="submit"
                className="button button-primary"
                disabled={submitting || selectedCharacters.length < 1}
              >
                {submitting ? '创建中…' : '创建绘本'}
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
          {(step === 'characters' || step === 'pages') && selectedCharacters.length < 1 ? (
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
