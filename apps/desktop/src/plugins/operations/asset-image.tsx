import { type PluginContext, PreviewImage } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

interface AssetImageProps {
  ctx: PluginContext
  id: string
  className?: string
  alt?: string
  thumbnail?: boolean
  eager?: boolean
}

interface Asset {
  name: string
  data: string
  mime?: string
}

function imageUrl(asset: Asset) {
  const extension = asset.name?.split('.').pop()?.toLowerCase()
  const mime = asset.mime ?? (extension === 'webp' ? 'image/webp' : extension === 'png' ? 'image/png' : 'image/jpeg')

  return `data:${mime};base64,${asset.data}`
}

export function AssetImage({
  ctx,
  id,
  thumbnail,
  eager,
  alt,
  className = 'max-h-80 w-full rounded object-contain'
}: AssetImageProps) {
  const path = '/assets/' + encodeURIComponent(id)
  const [image, setImage] = useState<{ ctx: PluginContext; path: string; name: string; src: string }>()
  const [failed, setFailed] = useState(false)
  const frame = useRef<HTMLSpanElement>(null)
  const loadOriginal = useCallback(async () => imageUrl(await ctx.rest<Asset>(path)), [ctx, path])
  const url = thumbnail ? path + '?thumbnail=true' : path

  useEffect(() => {
    let active = true
    setFailed(false)

    const load = async () => {
      try {
        const asset = await ctx.rest<Asset>(url)

        if (active) {
          setImage({ ctx, path: url, name: asset.name, src: imageUrl(asset) })
        }
      } catch {
        if (active) {
          setFailed(true)
        }
      }
    }

    // The request itself carries the bytes, so <img loading="lazy"> alone still fetches a whole gallery.
    let observer: IntersectionObserver | undefined

    if (!eager && frame.current && typeof IntersectionObserver !== 'undefined') {
      observer = new IntersectionObserver(
        entries => {
          if (active && entries.some(entry => entry.isIntersecting)) {
            observer?.disconnect()
            void load()
          }
        },
        { rootMargin: '300px' }
      )
      observer.observe(frame.current)
    } else {
      void load()
    }

    return () => {
      active = false
      observer?.disconnect()
    }
  }, [ctx, url, eager])

  if (failed) {
    return <span className="text-sm text-muted-foreground">图片不可用或已撤回</span>
  }

  if (image?.path !== url || image.ctx !== ctx) {
    return <span aria-label="正在加载图片" className="block min-h-12 w-full" ref={frame} />
  }

  return (
    <PreviewImage
      alt={alt || image.name || '图片'}
      className={className}
      downloadable
      key={url}
      loadOriginal={thumbnail ? loadOriginal : undefined}
      onError={() => setFailed(true)}
      src={image.src}
    />
  )
}
