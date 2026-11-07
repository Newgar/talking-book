import { useEffect, useState } from 'react'
import type { ArtStyle, Character } from '../../shared/types'
import { characterRefUrl } from '../api/local'
import {
  buildCharacterDetailRows,
  characterImagePath,
  characterVoicePath
} from '../lib/characterDetail'
import { ImagePreview } from './ImagePreview'

interface CharacterDetailDialogProps {
  character: Character | null
  styles?: ArtStyle[]
  onClose: () => void
}

/** 角色库详情弹窗：形象图、第一步资料与音色试听。 */
export function CharacterDetailDialog({
  character,
  styles,
  onClose
}: CharacterDetailDialogProps) {
  const [previewOpen, setPreviewOpen] = useState(false)

  useEffect(() => {
    setPreviewOpen(false)
  }, [character])

  if (!character) return null

  const imageUrl = characterRefUrl(character.id, characterImagePath(character))
  const voicePath = characterVoicePath(character)
  const voiceUrl = characterRefUrl(character.id, voicePath)
  const hasPreviewVoice = Boolean((character.voice_preview ?? '').trim())
  const voicePrompt = (character.voice_prompt ?? '').trim()
  const rows = buildCharacterDetailRows(character, styles)
  const name = character.name_cn.trim() || '未命名'

  return (
    <div className="modal-overlay" role="presentation">
      <div
        className="modal character-detail-modal"
        role="dialog"
        aria-modal="true"
        aria-label="绘本角色详情"
      >
        <div className="modal-header">
          <h2>绘本角色详情：{name}</h2>
          <button type="button" className="button button-small" onClick={onClose}>
            关闭
          </button>
        </div>

        <div className="modal-body">
          <div className="character-detail-body">
            <div className="character-detail-image">
              {imageUrl ? (
                <>
                  <img
                    className="clickable-image"
                    src={imageUrl}
                    alt={`${name}的角色形象图`}
                    title="点击预览"
                    role="button"
                    tabIndex={0}
                    onClick={() => setPreviewOpen(true)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault()
                        setPreviewOpen(true)
                      }
                    }}
                  />
                  <button
                    type="button"
                    className="button button-small"
                    onClick={() => setPreviewOpen(true)}
                  >
                    查看大图
                  </button>
                </>
              ) : (
                <>
                  <div className="character-detail-placeholder">暂无角色形象图</div>
                  <button type="button" className="button button-small" disabled>
                    查看大图
                  </button>
                </>
              )}
            </div>

            <div className="character-detail-info">
              <dl className="detail-rows">
                {rows.map((row) => (
                  <div className="detail-row" key={row.label}>
                    <dt>{row.label}</dt>
                    <dd>{row.value}</dd>
                  </div>
                ))}
              </dl>

              <div className="detail-voice">
                <h3>音色试听</h3>
                {voiceUrl ? (
                  <>
                    <audio controls src={voiceUrl} />
                    {hasPreviewVoice ? null : (
                      <p className="muted small">没有试音，播放的是参考音频。</p>
                    )}
                  </>
                ) : (
                  <p className="muted small">暂无音色试听</p>
                )}
                {voicePrompt ? (
                  <p className="muted small">音色描述：{voicePrompt}</p>
                ) : null}
              </div>
            </div>
          </div>
        </div>

        <div className="modal-footer">
          <button type="button" className="button" onClick={onClose}>
            关闭
          </button>
        </div>
      </div>

      <ImagePreview
        src={imageUrl}
        alt={`${name}的角色形象图`}
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
      />
    </div>
  )
}
