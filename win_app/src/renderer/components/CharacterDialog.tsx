import { useEffect, useMemo, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import type {
  ArtStyle,
  Character,
  CharacterAge,
  CharacterGender,
  CharacterOrigin,
  CharacterSpecies
} from '../../shared/types'
import {
  characterRefUrl,
  charactersApi,
  draftAssetUrl,
  primaryRefImage,
  stylesApi,
  toChineseError
} from '../api/local'
import {
  AGE_OPTIONS,
  GENDER_OPTIONS,
  REF_ACCEPT,
  SPECIES_OPTIONS,
  characterImageMode,
  createCharacterId,
  validateCharacterProfile,
  validateReferenceFile
} from '../lib/characterProfile'
import type { CharacterProfileInput } from '../lib/characterProfile'
import { VOICE_ACCEPT, canSaveVoice, validateVoiceFile } from '../lib/characterVoice'
import { ImagePreview } from './ImagePreview'
import { VoiceRecorderDialog } from './VoiceRecorderDialog'
import { ErrorBanner, Loading } from './ui'

const FALLBACK_STYLES: ArtStyle[] = [
  { id: '3d', name: '3D' },
  { id: 'modern', name: '现代' },
  { id: 'flat', name: '平面' },
  { id: 'watercolor', name: '水彩' },
  { id: 'storybook', name: '手绘绘本' },
  { id: 'ink', name: '国风' },
  { id: 'comic', name: '卡通描边' },
  { id: 'clay', name: '黏土' },
  { id: 'oil', name: '油画' }
]

const PREFERRED_STYLE = '3d'

type Step = 1 | 2 | 3

function pickDefaultStyle(styles: ArtStyle[], current?: string | null): string {
  if (current && styles.some((style) => style.id === current)) return current
  if (styles.some((style) => style.id === PREFERRED_STYLE)) return PREFERRED_STYLE
  if (styles.some((style) => style.id === 'modern')) return 'modern'
  return styles[0]?.id || ''
}

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const text = String(reader.result || '')
      const index = text.indexOf(',')
      resolve(index >= 0 ? text.slice(index + 1) : text)
    }
    reader.onerror = () => reject(reader.error || new Error('读取失败'))
    reader.readAsDataURL(file)
  })
}

interface CharacterDialogProps {
  open: boolean
  /** 传入角色表示编辑，否则为新建。 */
  character?: Character | null
  onClose: () => void
  onSaved: (character: Character) => void
}

export function CharacterDialog({
  open,
  character,
  onClose,
  onSaved
}: CharacterDialogProps) {
  const editing = Boolean(character)
  const totalSteps = editing ? 2 : 3
  const [step, setStep] = useState<Step>(1)
  const [nameCn, setNameCn] = useState('')
  const [speciesType, setSpeciesType] = useState<CharacterSpecies>('humanoid_animal')
  const [speciesName, setSpeciesName] = useState('')
  const [gender, setGender] = useState<CharacterGender>('unspecified')
  const [ageGroup, setAgeGroup] = useState<CharacterAge>('unspecified')
  const [personality, setPersonality] = useState('')
  const [appearance, setAppearance] = useState('')
  const [voiceStyle, setVoiceStyle] = useState('')
  const [originType, setOriginType] = useState<CharacterOrigin>('original')
  const [artStyle, setArtStyle] = useState('')
  const [styles, setStyles] = useState<ArtStyle[]>(FALLBACK_STYLES)
  const [stylesNotice, setStylesNotice] = useState('')
  const [refPath, setRefPath] = useState('')
  const [refName, setRefName] = useState('')
  const [refUploading, setRefUploading] = useState(false)

  /** 已确认使用的草稿图。 */
  const [currentDraft, setCurrentDraft] = useState('')
  /** 重新生成后待对比的新图，未选择前不能保存。 */
  const [newDraft, setNewDraft] = useState('')
  const [generating, setGenerating] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  /** 第 2 步点击图片后全屏预览的地址。 */
  const [previewImage, setPreviewImage] = useState('')

  /** 第 3 步：参考音频与试音。 */
  const [refAudioB64, setRefAudioB64] = useState('')
  const [refAudioName, setRefAudioName] = useState('')
  const [voiceKey, setVoiceKey] = useState('')
  const [voicePrompt, setVoicePrompt] = useState('')
  const [previewAudioPath, setPreviewAudioPath] = useState('')
  const [previewText, setPreviewText] = useState('')
  const [voiceSeed, setVoiceSeed] = useState<number | null>(null)
  const [voiceGenerating, setVoiceGenerating] = useState(false)

  /** 第 3 步：现场录音。 */
  const [hasMic, setHasMic] = useState(false)
  const [recorderOpen, setRecorderOpen] = useState(false)

  useEffect(() => {
    if (!open) return
    setStep(1)
    setNameCn(character?.name_cn ?? '')
    setSpeciesType(character?.species_type ?? 'humanoid_animal')
    setSpeciesName(character?.species_name ?? '')
    setGender(character?.gender ?? 'unspecified')
    setAgeGroup(character?.age_group ?? 'unspecified')
    setPersonality(character?.personality ?? '')
    setAppearance(character?.appearance ?? '')
    setVoiceStyle(character?.voice_style ?? '')
    setOriginType(character?.origin_type === 'existing' ? 'existing' : 'original')
    // 默认 3D 画风；真实画风列表返回后会按后端可用项校正。
    setArtStyle(character?.art_style ?? PREFERRED_STYLE)
    setRefPath('')
    setRefName('')
    setRefUploading(false)
    setCurrentDraft('')
    setNewDraft('')
    setGenerating(false)
    setSaving(false)
    setError('')
    setPreviewImage('')
    setStylesNotice('')
    setRefAudioB64('')
    setRefAudioName('')
    setVoiceKey(character?.voice_id ?? '')
    setVoicePrompt(character?.voice_prompt ?? '')
    setPreviewAudioPath(character?.voice_preview ?? '')
    setPreviewText('')
    setVoiceSeed(character?.voice_seed ?? null)
    setVoiceGenerating(false)
    setRecorderOpen(false)
  }, [open, character])

  useEffect(() => {
    if (!open) return
    let cancelled = false

    async function detectMic() {
      const mediaDevices = navigator.mediaDevices
      if (!mediaDevices || typeof mediaDevices.enumerateDevices !== 'function') {
        if (!cancelled) setHasMic(false)
        return
      }
      try {
        const devices = await mediaDevices.enumerateDevices()
        if (!cancelled) {
          setHasMic(devices.some((device) => device.kind === 'audioinput'))
        }
      } catch {
        if (!cancelled) setHasMic(false)
      }
    }

    void detectMic()
    const mediaDevices = navigator.mediaDevices
    if (mediaDevices?.addEventListener) {
      mediaDevices.addEventListener('devicechange', detectMic)
    }
    return () => {
      cancelled = true
      if (mediaDevices?.removeEventListener) {
        mediaDevices.removeEventListener('devicechange', detectMic)
      }
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    let cancelled = false

    async function loadStyles() {
      try {
        const list = await stylesApi.list()
        if (cancelled) return
        const available = list.length > 0 ? list : FALLBACK_STYLES
        setStyles(available)
        setArtStyle((current) => pickDefaultStyle(available, current || character?.art_style))
        setStylesNotice(list.length > 0 ? '' : '云端未返回画风，已使用内置画风。')
      } catch (loadError) {
        if (cancelled) return
        setStyles(FALLBACK_STYLES)
        setArtStyle((current) => pickDefaultStyle(FALLBACK_STYLES, current || character?.art_style))
        setStylesNotice(`画风列表读取失败，已使用内置画风：${toChineseError(loadError)}`)
      }
    }

    void loadStyles()
    return () => {
      cancelled = true
    }
  }, [open, character])

  const busy = generating || saving || refUploading || voiceGenerating
  const existingAvatar = useMemo(
    () =>
      character
        ? characterRefUrl(character.id, character.avatar || primaryRefImage(character))
        : '',
    [character]
  )

  /** 第 2 步的统一图片预览属性：点击、Enter、空格都能放大。 */
  function previewProps(src: string, alt: string, extraClass = '') {
    return {
      className: extraClass ? `${extraClass} clickable-image` : 'clickable-image',
      src,
      alt,
      title: '点击预览',
      role: 'button' as const,
      tabIndex: 0,
      onClick: () => setPreviewImage(src),
      onKeyDown: (event: ReactKeyboardEvent<HTMLImageElement>) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          setPreviewImage(src)
        }
      }
    }
  }

  if (!open) return null

  function profileInput(): CharacterProfileInput {
    return {
      nameCn,
      speciesType,
      speciesName,
      gender,
      ageGroup,
      personality,
      appearance,
      voiceStyle
    }
  }

  function goNext() {
    const message = validateCharacterProfile(profileInput())
    if (message) {
      setError(message)
      return
    }
    setError('')
    setStep(2)
  }

  function goVoice() {
    if (!editing) {
      if (originType === 'existing' && !refPath) {
        setError('请先上传角色形象图')
        return
      }
      if (!currentDraft) {
        setError(missingImageMessage())
        return
      }
    }
    const message = validateCharacterProfile(profileInput())
    if (message) {
      setStep(1)
      setError(message)
      return
    }
    setError('')
    setStep(3)
  }

  /** 缺图提示按角色来源区分：已有角色只需上传，原创角色需要生图。 */
  function missingImageMessage(): string {
    return originType === 'existing' ? '请先上传角色形象图' : '请先生成并选择角色形象'
  }

  function handleOriginChange(value: CharacterOrigin) {
    setOriginType(value)
    setCurrentDraft('')
    setNewDraft('')
    setError('')
    if (value === 'existing' && refPath) {
      setCurrentDraft(refPath)
    }
  }

  async function handleRefChange(file: File | undefined) {
    if (!file) return
    const invalid = validateReferenceFile(file)
    if (invalid) {
      setError(invalid)
      return
    }
    setError('')
    setRefUploading(true)
    try {
      const result = await charactersApi.uploadTempRef(file)
      setRefPath(result.path)
      setRefName(file.name)
      if (characterImageMode(originType) === 'upload') {
        // 已有角色：上传图直接作为角色形象，不走生图。
        setCurrentDraft(result.path)
        setNewDraft('')
      }
    } catch (uploadError) {
      setRefPath('')
      setRefName('')
      setError(`参考图上传失败：${toChineseError(uploadError)}`)
    } finally {
      setRefUploading(false)
    }
  }

  function clearRef() {
    if (currentDraft === refPath) {
      setCurrentDraft('')
      setNewDraft('')
    }
    setRefPath('')
    setRefName('')
  }

  async function handleVoiceChange(file: File | undefined) {
    if (!file) return
    const invalid = validateVoiceFile(file)
    if (invalid) {
      setError(invalid)
      return
    }
    setError('')
    try {
      const encoded = await readBase64(file)
      setRefAudioB64(encoded)
      setRefAudioName(file.name)
      // 换了参考音色，旧的音色与试音作废。
      setVoiceKey('')
      setVoicePrompt('')
      setPreviewAudioPath('')
      setPreviewText('')
      setVoiceSeed(null)
    } catch {
      setRefAudioB64('')
      setRefAudioName('')
      setError('参考音频读取失败，请换一个文件')
    }
  }

  async function handleRecorded(file: File) {
    await handleVoiceChange(file)
    setRecorderOpen(false)
  }

  function clearVoiceAudio() {
    setRefAudioB64('')
    setRefAudioName('')
    setVoiceKey('')
    setVoicePrompt('')
    setPreviewAudioPath('')
    setPreviewText('')
    setVoiceSeed(null)
  }

  function voicePreviewUrl(): string {
    const path = (previewAudioPath || '').trim()
    if (!path) return ''
    if (character && !path.startsWith('characters/')) {
      return characterRefUrl(character.id, path)
    }
    return draftAssetUrl(path)
  }

  async function generateVoice() {
    const profile = profileInput()
    const profileError = validateCharacterProfile(profile)
    if (profileError) {
      setStep(1)
      setError(profileError)
      return
    }
    setVoiceGenerating(true)
    setError('')
    try {
      const result = await charactersApi.previewVoice({
        character: {
          name_cn: profile.nameCn.trim(),
          species_type: speciesType,
          species_name: profile.speciesName.trim(),
          gender,
          age_group: ageGroup,
          personality: profile.personality.trim(),
          appearance: profile.appearance.trim(),
          voice_style: profile.voiceStyle.trim() || null
        },
        ...(refAudioB64 ? { ref_audio_b64: refAudioB64 } : {})
      })
      setVoiceKey(result.voice_key)
      setVoicePrompt(result.voice_prompt ?? '')
      setPreviewAudioPath(result.audio_path)
      setPreviewText(result.preview_text)
      setVoiceSeed(result.seed)
    } catch (previewError) {
      setError(toChineseError(previewError))
    } finally {
      setVoiceGenerating(false)
    }
  }

  async function rerollVoice() {
    if (!voiceKey) return
    setVoiceGenerating(true)
    setError('')
    try {
      const result = await charactersApi.rerollVoice(voiceKey)
      setPreviewAudioPath(result.audio_path)
      setPreviewText(result.preview_text)
      setVoiceSeed(result.seed)
    } catch (previewError) {
      setError(toChineseError(previewError))
    } finally {
      setVoiceGenerating(false)
    }
  }

  async function generate() {
    if (characterImageMode(originType) === 'upload') {
      setError('已有角色直接使用上传图片，无需生成')
      return
    }
    const profile = profileInput()
    const profileError = validateCharacterProfile(profile)
    if (profileError) {
      setStep(1)
      setError(profileError)
      return
    }
    if (originType === 'original' && !artStyle) {
      setError('原创角色必须选择画风')
      return
    }
    if (newDraft) {
      setError('请先在「当前图 / 新图」中选择一张，再重新生成')
      return
    }

    setGenerating(true)
    setError('')
    try {
      const result = await charactersApi.preview({
        name_cn: profile.nameCn.trim(),
        species_type: speciesType,
        species_name: profile.speciesName.trim(),
        gender,
        age_group: ageGroup,
        personality: profile.personality.trim(),
        appearance: profile.appearance.trim(),
        voice_style: profile.voiceStyle.trim() || null,
        origin_type: originType,
        art_style: originType === 'original' ? artStyle : null,
        ...(refPath ? { ref_image_path: refPath } : {})
      })
      const image = result.image || (result.draft_id ? `characters/_drafts/${result.draft_id}.png` : '')
      if (!image) {
        setError('云端没有返回角色图片，请稍后重试')
        return
      }
      if (currentDraft) {
        setNewDraft(image)
      } else {
        setCurrentDraft(image)
      }
    } catch (previewError) {
      setError(toChineseError(previewError))
    } finally {
      setGenerating(false)
    }
  }

  function chooseCurrent() {
    setNewDraft('')
  }

  function chooseNew() {
    if (!newDraft) return
    setCurrentDraft(newDraft)
    setNewDraft('')
  }

  async function save() {
    const profile = profileInput()
    const profileError = validateCharacterProfile(profile)
    if (profileError) {
      setStep(1)
      setError(profileError)
      return
    }
    if (newDraft) {
      setError('请先在「当前图 / 新图」中选择一张')
      return
    }
    if (!editing) {
      if (originType === 'existing' && !refPath) {
        setError('请先上传角色形象图')
        return
      }
      if (!currentDraft) {
        setError(missingImageMessage())
        return
      }
    }
    if (!editing && originType === 'original' && !artStyle) {
      setError('原创角色必须选择画风')
      return
    }
    if (!editing && !canSaveVoice(voiceKey, previewAudioPath)) {
      setError('请先生成音色并试听')
      return
    }

    setSaving(true)
    setError('')
    try {
      const base = {
        name_cn: profile.nameCn.trim(),
        species_type: speciesType,
        species_name: profile.speciesName.trim(),
        gender,
        age_group: ageGroup,
        personality: profile.personality.trim(),
        appearance: profile.appearance.trim(),
        voice_style: profile.voiceStyle.trim() || null,
        ...(originType === 'original' ? { art_style: artStyle } : { art_style: null }),
        ...(refPath ? { ref_images: [refPath] } : {}),
        ...(currentDraft ? { draft_image: currentDraft } : {})
      }
      const saved = character
        ? await charactersApi.update(character.id, base)
        : await charactersApi.create({
            id: createCharacterId(),
            name_en: '',
            origin_type: originType,
            ...base,
            voice_id: voiceKey,
            voice_prompt: voicePrompt || null,
            voice_preview: previewAudioPath,
            voice_seed: voiceSeed
          })
      onSaved(saved)
      onClose()
    } catch (saveError) {
      setError(toChineseError(saveError))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-overlay" role="presentation">
      <div
        className="modal character-modal"
        role="dialog"
        aria-modal="true"
        aria-label={editing ? '编辑绘本角色' : '新建绘本角色'}
      >
        <div className="modal-header">
          <div>
            <h2>{editing ? `编辑绘本角色：${character?.name_cn || ''}` : '新建绘本角色'}</h2>
            <p className="muted small">这里创建的是绘本角色，会用于后续每页插图和配音。</p>
            <p className="muted small">
              {step === 1
                ? `第 1 步 / 共 ${totalSteps} 步 · 绘本角色资料`
                : step === 2
                  ? `第 2 步 / 共 ${totalSteps} 步 · 生成角色形象`
                  : '第 3 步 / 共 3 步 · 生成角色音色'}
            </p>
          </div>
          <button
            type="button"
            className="button button-small"
            disabled={busy}
            onClick={onClose}
          >
            关闭
          </button>
        </div>

        <div className="modal-body">
          {error ? <ErrorBanner message={error} /> : null}

          {step === 1 ? (
            <div className="stack">
              <label className="field">
                <span>名字 *</span>
                <input
                  value={nameCn}
                  maxLength={100}
                  placeholder="例如：佩奇"
                  autoFocus
                  disabled={busy}
                  onChange={(event) => setNameCn(event.target.value)}
                />
              </label>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <label className="field">
                  <span>角色类型 *</span>
                  <select
                    value={speciesType}
                    disabled={busy}
                    onChange={(event) =>
                      setSpeciesType(event.target.value as CharacterSpecies)
                    }
                  >
                    {SPECIES_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                {speciesType !== 'human' ? (
                  <label className="field">
                    <span>具体物种 *</span>
                    <input
                      value={speciesName}
                      maxLength={100}
                      placeholder="例如：猪 / 兔子 / 龙"
                      disabled={busy}
                      onChange={(event) => setSpeciesName(event.target.value)}
                    />
                  </label>
                ) : null}
                <label className="field">
                  <span>性别 *</span>
                  <select
                    value={gender}
                    disabled={busy}
                    onChange={(event) => setGender(event.target.value as CharacterGender)}
                  >
                    {GENDER_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>年龄段 *</span>
                  <select
                    value={ageGroup}
                    disabled={busy}
                    onChange={(event) => setAgeGroup(event.target.value as CharacterAge)}
                  >
                    {AGE_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="field">
                <span>性格 / 特点 *</span>
                <textarea
                  value={personality}
                  maxLength={2000}
                  rows={3}
                  placeholder="例如：爱笑、喜欢跳泥坑"
                  disabled={busy}
                  onChange={(event) => setPersonality(event.target.value)}
                />
              </label>

              <label className="field">
                <span>外形描述 *</span>
                <textarea
                  value={appearance}
                  maxLength={2000}
                  rows={3}
                  placeholder="例如：穿红色连衣裙、粉色皮肤、圆耳朵"
                  disabled={busy}
                  onChange={(event) => setAppearance(event.target.value)}
                />
              </label>

              <label className="field">
                <span>音色补充（选填）</span>
                <textarea
                  value={voiceStyle}
                  maxLength={500}
                  rows={2}
                  placeholder="例如：音调偏高、语速偏快；留空则自动推断"
                  disabled={busy}
                  onChange={(event) => setVoiceStyle(event.target.value)}
                />
              </label>
            </div>
          ) : step === 2 ? (
            <div className="stack">
              {editing ? (
                <p className="muted small">
                  角色来源：
                  {originType === 'existing' ? '已有角色' : '原创角色'}。
                  {originType === 'existing'
                    ? '上传新图会直接替换角色形象。'
                    : '可重新上传参考图并生成新形象。'}
                </p>
              ) : (
                <div className="source-options" role="radiogroup" aria-label="角色来源">
                  <label
                    className={`source-option${originType === 'existing' ? ' selected' : ''}`}
                  >
                    <input
                      type="radio"
                      name="originType"
                      value="existing"
                      checked={originType === 'existing'}
                      disabled={busy}
                      onChange={() => handleOriginChange('existing')}
                    />
                    <span>
                      <strong>已有角色</strong>
                      <small>上传一张图直接作为绘本角色形象，不需要生图</small>
                    </span>
                  </label>
                  <label
                    className={`source-option${originType === 'original' ? ' selected' : ''}`}
                  >
                    <input
                      type="radio"
                      name="originType"
                      value="original"
                      checked={originType === 'original'}
                      disabled={busy}
                      onChange={() => handleOriginChange('original')}
                    />
                    <span>
                      <strong>原创角色</strong>
                      <small>选择画风，生成一张儿童绘本角色参考表</small>
                    </span>
                  </label>
                </div>
              )}

              {originType === 'original' ? (
                <label className="field">
                  <span>画风 *</span>
                  <select
                    value={artStyle}
                    disabled={busy || styles.length === 0}
                    onChange={(event) => setArtStyle(event.target.value)}
                  >
                    {styles.map((style) => (
                      <option key={style.id} value={style.id}>
                        {style.name}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {stylesNotice ? <p className="muted small">{stylesNotice}</p> : null}

              <div className="field">
                <span>
                  {originType === 'existing' ? '角色形象图 *' : '参考图（选填）'}
                </span>
                <div className="ref-upload-row">
                  <label className={`button button-small${busy ? ' disabled' : ''}`}>
                    {refUploading
                      ? '上传中…'
                      : refPath
                        ? originType === 'existing'
                          ? '更换角色图'
                          : '更换参考图'
                        : originType === 'existing'
                          ? '上传角色图'
                          : '上传参考图'}
                    <input
                      type="file"
                      accept={REF_ACCEPT}
                      hidden
                      disabled={busy}
                      onChange={(event) => {
                        const file = event.target.files?.[0]
                        event.target.value = ''
                        void handleRefChange(file)
                      }}
                    />
                  </label>
                  {refPath ? (
                    <button
                      type="button"
                      className="button button-small button-danger"
                      disabled={busy}
                      onClick={clearRef}
                    >
                      {originType === 'existing' ? '删除角色图' : '删除参考图'}
                    </button>
                  ) : null}
                  <span className="muted small">
                    {refName || '支持 png / jpg / webp，不超过 10MB'}
                  </span>
                </div>
                {originType === 'existing' ? (
                  <p className="muted small">
                    请上传只有该角色一人、没有其他人物、背景简洁的图片；这张图会作为绘本角色形象和后续生图参考。
                  </p>
                ) : null}
                {refPath ? (
                  <img
                    {...previewProps(
                      draftAssetUrl(refPath),
                      originType === 'existing' ? '角色形象图预览' : '参考图预览',
                      'ref-preview'
                    )}
                  />
                ) : null}
              </div>

              {existingAvatar && !currentDraft && !newDraft ? (
                <div className="draft-card">
                  <div className="draft-card-title">当前头像</div>
                  <img {...previewProps(existingAvatar, '当前头像')} />
                </div>
              ) : null}

              {generating ? (
                <Loading label="正在生成角色形象，最长可能需要 180 秒，请勿关闭窗口…" />
              ) : null}

              {currentDraft && newDraft ? (
                <div className="draft-compare">
                  <div className="draft-card">
                    <div className="draft-card-title">当前图</div>
                    <img {...previewProps(draftAssetUrl(currentDraft), '当前角色图')} />
                    <button type="button" className="button button-small" onClick={chooseCurrent}>
                      选择当前图
                    </button>
                  </div>
                  <div className="draft-card draft-card-new">
                    <div className="draft-card-title">新图</div>
                    <img {...previewProps(draftAssetUrl(newDraft), '新生成的角色图')} />
                    <button
                      type="button"
                      className="button button-small button-primary"
                      onClick={chooseNew}
                    >
                      选择新图
                    </button>
                  </div>
                  <p className="muted small draft-hint">
                    请明确选择其中一张，未选择前不能保存；另一张会被丢弃。
                  </p>
                </div>
              ) : currentDraft ? (
                <div className="draft-card">
                  <div className="draft-card-title">
                    {originType === 'existing' ? '角色形象图（上传）' : '当前图（已选择）'}
                  </div>
                  <img {...previewProps(draftAssetUrl(currentDraft), '当前角色图')} />
                </div>
              ) : null}

              {originType === 'original' ? (
                <button
                  type="button"
                  className="button"
                  disabled={busy}
                  onClick={() => void generate()}
                >
                  {generating ? '生成中…' : currentDraft ? '重新生成' : '生成角色形象'}
                </button>
              ) : null}
            </div>
          ) : (
            <div className="stack">
              <p className="muted small">
                为这个绘本角色生成音色。不上传参考音频时，会根据名字、类型、性别、年龄和外形生成音色；上传后按参考音频复刻。
              </p>

              <div className="field">
                <span>参考音色（选填）</span>
                <div className="ref-upload-row">
                  <label className={`button button-small${busy ? ' disabled' : ''}`}>
                    {refAudioName ? '更换参考音频' : '上传参考音频'}
                    <input
                      type="file"
                      accept={VOICE_ACCEPT}
                      hidden
                      disabled={busy}
                      onChange={(event) => {
                        const file = event.target.files?.[0]
                        event.target.value = ''
                        void handleVoiceChange(file)
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    className="button button-small"
                    disabled={busy || !hasMic}
                    title={hasMic ? undefined : '未检测到麦克风'}
                    onClick={() => setRecorderOpen(true)}
                  >
                    现场录音
                  </button>
                  {refAudioName ? (
                    <button
                      type="button"
                      className="button button-small button-danger"
                      disabled={busy}
                      onClick={clearVoiceAudio}
                    >
                      删除参考音频
                    </button>
                  ) : null}
                  <span className="muted small">
                    {!hasMic
                      ? '未检测到麦克风，无法录音'
                      : refAudioName || '支持 wav / mp3，不超过 10MB'}
                  </span>
                </div>
              </div>

              {voiceGenerating ? (
                <Loading label="正在生成音色和试音，最长可能需要 60 秒，请勿关闭窗口…" />
              ) : null}

              {voiceKey ? (
                <div className="draft-card">
                  <div className="draft-card-title">试音</div>
                  <audio controls src={voicePreviewUrl()} style={{ width: '100%' }} />
                  {voicePrompt ? (
                    <p className="muted small">音色描述：{voicePrompt}</p>
                  ) : null}
                  {previewText ? (
                    <p className="muted small">试音文本：{previewText}</p>
                  ) : null}
                </div>
              ) : null}

              {!voiceKey && !voiceGenerating ? (
                <button
                  type="button"
                  className="button button-primary"
                  disabled={busy}
                  onClick={() => void generateVoice()}
                >
                  生成音色
                </button>
              ) : null}
            </div>
          )}
        </div>

        <div className="modal-footer">
          <div className="inline-actions">
            {step > 1 ? (
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() => {
                  setError('')
                  setStep((step - 1) as Step)
                }}
              >
                上一步
              </button>
            ) : null}
          </div>
          <div className="inline-actions">
            <button type="button" className="button" disabled={busy} onClick={onClose}>
              取消
            </button>
            {step === 1 ? (
              <button type="button" className="button button-primary" onClick={goNext}>
                下一步
              </button>
            ) : step === 2 ? (
              editing ? (
                <button
                  type="button"
                  className="button button-primary"
                  disabled={busy || Boolean(newDraft)}
                  onClick={() => void save()}
                >
                  {saving ? '保存中…' : '保存'}
                </button>
              ) : (
                <button
                  type="button"
                  className="button button-primary"
                  disabled={busy}
                  onClick={goVoice}
                >
                  下一步
                </button>
              )
            ) : (
              <>
                {voiceKey ? (
                  <button
                    type="button"
                    className="button"
                    disabled={busy}
                    onClick={() => void rerollVoice()}
                  >
                    {voiceGenerating ? '重抽中…' : '重抽'}
                  </button>
                ) : null}
                <button
                  type="button"
                  className="button button-primary"
                  disabled={busy || !canSaveVoice(voiceKey, previewAudioPath)}
                  onClick={() => void save()}
                >
                  {saving ? '保存中…' : '保存'}
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      <VoiceRecorderDialog
        open={recorderOpen}
        onClose={() => setRecorderOpen(false)}
        onConfirm={(file) => void handleRecorded(file)}
        busy={busy}
      />

      <ImagePreview
        src={previewImage}
        alt="角色图片预览"
        open={Boolean(previewImage)}
        onClose={() => setPreviewImage('')}
      />
    </div>
  )
}
