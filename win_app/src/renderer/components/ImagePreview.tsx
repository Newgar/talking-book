import { useEffect } from 'react'

interface ImagePreviewProps {
  src: string
  alt?: string
  open: boolean
  onClose: () => void
}

/** 全屏图片预览：点击遮罩或按 Esc 关闭，点击图片本身不关闭。 */
export function ImagePreview({ src, alt, open, onClose }: ImagePreviewProps) {
  useEffect(() => {
    if (!open || !src) return
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [open, src, onClose])

  if (!open || !src) return null

  return (
    <div
      className="image-preview-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="图片预览"
      onClick={onClose}
    >
      <button
        type="button"
        className="button button-small image-preview-close"
        onClick={onClose}
      >
        关闭
      </button>
      <img
        className="image-preview image-preview-image"
        src={src}
        alt={alt || '图片预览'}
        onClick={(event) => event.stopPropagation()}
      />
    </div>
  )
}
