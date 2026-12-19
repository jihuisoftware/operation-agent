import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { AssetImage } from './asset-image'

interface ImageRow {
  id: string
  name: string
  authorized: boolean
  revoked?: boolean
  sha256: string
}

interface Page {
  asset: ImageRow[]
  next?: string | null
}

interface Props {
  ctx: PluginContext
  busy: boolean
  send: (digest: string, covers: boolean) => void
}

export function AndroidAsset({ ctx, busy, send }: Props) {
  const [query, setQuery] = useState<{ covers: boolean; before?: string }>()
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState(false)
  const [selected, setSelected] = useState<ImageRow>()

  useEffect(() => {
    if (!query) { return }
    let active = true
    const params = new URLSearchParams()

    if (query.covers) { params.set('filter', 'covers') }

    if (query.before) { params.set('before', query.before) }
    const url = '/library/assets' + (params.size ? '?' + params : '')

    void ctx.rest<Page>(url).then(data => {
      if (active) {
        setPage({ ...data, asset: data.asset.filter(row =>
          row.authorized === true && !row.revoked && row.id === row.sha256 && /^[a-f0-9]{64}$/.test(row.id)) })
      }
    }).catch(() => { if (active) { setError(true) } })

    return () => { active = false }
  }, [ctx, query])

  function load(covers: boolean, before?: string) {
    setSelected(undefined)
    setError(false)
    setPage(undefined)
    setQuery({ covers, before })
  }

  if (!query) {
    return <Button disabled={busy} onClick={() => load(false)} size="sm" variant="outline">从素材库导出图片</Button>
  }

  return <div aria-label="选择手机图片" className="space-y-2" role="group">
    <div className="flex flex-wrap gap-2">
      <Button aria-pressed={!query.covers} disabled={busy} onClick={() => load(false)} size="sm" variant="outline">图片素材</Button>
      <Button aria-pressed={query.covers} disabled={busy} onClick={() => load(true)} size="sm" variant="outline">封面</Button>
      <Button disabled={busy} onClick={() => { setQuery(undefined); setSelected(undefined) }} size="sm" variant="ghost">收起选图</Button>
    </div>
    {error && <p role="alert">素材读取失败，请重新选择分类。</p>}
    {!error && !page && <p role="status">正在读取可用图片…</p>}
    {page && !page.asset.length && <p>当前页没有已授权的图片。</p>}
    {page && page.asset.length > 0 && <select aria-label="选择已授权图片" className="w-full rounded border bg-background p-2"
      disabled={busy} onChange={event => setSelected(page.asset.find(item => item.id === event.target.value))}
      value={selected?.id ?? ''}>
      <option value="">请选择一张图片</option>
      {page.asset.map(item => <option key={item.id} value={item.id}>{item.name} · {item.id.slice(0, 8)}</option>)}
    </select>}
    {page?.next && <Button disabled={busy} onClick={() => load(query.covers, page.next!)} size="sm" variant="ghost">下一页</Button>}
    {selected && <>
      <AssetImage alt="待导出的图片" className="mx-auto max-h-[18vh] max-w-full object-contain" ctx={ctx} eager id={selected.id} thumbnail />
      <p>将原图保存到手机的下载目录。其他应用可能读取图片和拍摄信息。断开后仍保留，需在手机上手动删除。</p>
      <Button disabled={busy} onClick={() => send(selected.id, query.covers)} size="sm">核对并导出原图</Button>
    </>}
  </div>
}
