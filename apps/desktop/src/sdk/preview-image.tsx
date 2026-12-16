import { type ComponentProps, useEffect, useState } from 'react'

import { ImageLightbox } from '@/components/chat/zoomable-image'
import { Button } from '@/components/ui/button'
import { useImageDownload } from '@/hooks/use-image-download'
import { useI18n } from '@/i18n'
import { cn } from '@/lib/utils'

interface PreviewProps {
  src: string
  alt: string
  loadOriginal?: () => Promise<string>
  downloadable?: boolean
}

interface PreviewImageProps extends PreviewProps {
  className?: string
  onError?: ComponentProps<'img'>['onError']
}

export function PreviewImage({ className, onError, ...props }: PreviewImageProps) {
  const [open, setOpen] = useState(false)
  const { t } = useI18n()

  return (
    <>
      <button
        aria-label={t.desktop.openImage + ' · ' + props.alt}
        className={cn('block cursor-zoom-in overflow-hidden focus-visible:ring-2 focus-visible:ring-ring', className)}
        onClick={event => {
          event.stopPropagation()
          setOpen(true)
        }}
        type="button"
      >
        <img
          alt={props.alt}
          className="block size-full max-h-[inherit] [object-fit:inherit]"
          loading="lazy"
          onError={onError}
          src={props.src}
        />
      </button>
      {open && <OriginalImage {...props} onOpenChange={setOpen} />}
    </>
  )
}

function OriginalImage({
  src,
  alt,
  loadOriginal,
  downloadable,
  onOpenChange
}: PreviewProps & {
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useI18n()
  const [original, setOriginal] = useState('')
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!loadOriginal) {
      return
    }

    let active = true
    setFailed(false)
    setOriginal('')
    void loadOriginal().then(
      value => {
        if (active) {
          setOriginal(value)
        }
      },
      () => {
        if (active) {
          setFailed(true)
        }
      }
    )

    return () => {
      active = false
    }
  }, [loadOriginal, attempt])

  const full = loadOriginal ? original : src
  const { download, saving } = useImageDownload(full)

  const notice = failed ? (
    <span role="alert">
      原图加载失败{' '}
      <Button onClick={() => setAttempt(n => n + 1)} size="sm" variant="link">
        重试
      </Button>
    </span>
  ) : (
    <span role="status">正在加载原图…</span>
  )

  return (
    <ImageLightbox
      alt={alt}
      copy={t.desktop}
      notice={!full && notice}
      onClick={downloadable && full ? download : undefined}
      onOpenChange={onOpenChange}
      open
      saving={saving}
      src={full || src}
    />
  )
}
