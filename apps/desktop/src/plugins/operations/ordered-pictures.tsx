import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { AssetImage } from './asset-image'

interface PictureProps {
  ctx: PluginContext
  ids: string[]
  choices: { id: string; name: string }[]
  limit?: number
  locked?: string
  onChange?: (ids: string[]) => void
}

export function OrderedPictures({ ctx, ids, choices, limit = 18, locked, onChange }: PictureProps) {
  const [index, select] = useState(0)
  const current = Math.min(index, ids.length - 1)
  const id = ids[current]

  function move(delta: number) {
    const ordered = [...ids]
    const next = current + delta
    ordered.splice(current, 1)
    ordered.splice(next, 0, id)
    onChange?.(ordered)
    select(next)
  }

  return <div className="space-y-2">
    {id && <AssetImage alt={`预览图 ${current + 1}`} className="h-56 w-full rounded-lg bg-muted/30 object-contain" ctx={ctx} eager id={id} />}
    {id && <div className="flex flex-wrap items-center justify-center gap-2">
      {ids.length > 1 && ids.map((key, i) =>
        <Button aria-label={`查看第 ${i + 1} 张`} aria-pressed={i === current} key={key} onClick={() => select(i)} size="sm"
          variant={i === current ? 'secondary' : 'ghost'}>{i + 1}</Button>)}
      {locked && id === locked && <span className="text-xs text-muted-foreground">创作卡实拍 · 必须保留</span>}
    </div>}
    {onChange && <div className="flex flex-wrap items-center justify-center gap-2">
      {id && <>
        <Button disabled={current === 0} onClick={() => move(-1)} size="sm" variant="outline">前移</Button>
        <Button disabled={current === ids.length - 1} onClick={() => move(1)} size="sm" variant="outline">后移</Button>
        <Button disabled={id === locked || ids.length === 1} onClick={() => onChange(ids.filter(key => key !== id))} size="sm" variant="ghost">移除这张</Button>
      </>}
      <select aria-label="添加已授权图片" className="max-w-full rounded border bg-background p-2 text-sm" disabled={ids.length >= limit}
        onChange={e => { onChange([...ids, e.target.value]); select(ids.length) }} value="">
        <option disabled value="">添加已授权图片</option>
        {choices.filter(asset => !ids.includes(asset.id)).map(asset =>
          <option key={asset.id} value={asset.id}>{asset.name}</option>)}
      </select>
      <span className="text-xs text-muted-foreground">第 1 张作为封面 · 共 {ids.length} 张</span>
    </div>}
  </div>
}
