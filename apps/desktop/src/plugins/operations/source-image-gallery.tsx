import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useId, useLayoutEffect, useRef, useState } from 'react'

import { type ReferenceImage, ReferencePreview } from './source-image-preview'

interface SourceImageGalleryProps {
  ctx: PluginContext
  images: ReferenceImage[]
}

const minimumColumnWidth = 200

export function SourceImageGallery({ ctx, images }: SourceImageGalleryProps) {
  const grid = useRef<HTMLUListElement>(null)
  const gridId = useId()
  const [columns, setColumns] = useState(1)
  const [expanded, setExpanded] = useState(false)

  useLayoutEffect(() => {
    const element = grid.current
    if (!element) return

    const measure = (width: number) => {
      const gap = Number.parseFloat(getComputedStyle(element).columnGap) || 0
      setColumns(Math.max(1, Math.floor((width + gap) / (minimumColumnWidth + gap))))
    }
    measure(element.clientWidth)
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const limit = columns * 2
  const visible = expanded ? images : images.slice(0, limit)

  return (
    <div className="space-y-2">
      <ul aria-label="资料图片" className="grid gap-3" id={gridId} ref={grid}
        style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
        {visible.map((image, index) => (
          <li key={image.id}>
            <ReferencePreview ctx={ctx} image={image} defer={index >= 3} />
          </li>
        ))}
      </ul>
      {images.length > limit && (
        <div className="flex justify-center">
          <Button aria-controls={gridId} aria-expanded={expanded} onClick={() => setExpanded(!expanded)} variant="outline">
            {expanded ? '收起图片' : `查看全部图片（共 ${images.length} 张）`}
          </Button>
        </div>
      )}
    </div>
  )
}
