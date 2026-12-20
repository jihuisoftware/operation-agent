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

type Api = NonNullable<NonNullable<Window['hermesDesktop']>['androidUsb']>
export type CopyHistory = { digest: string } & Extract<Awaited<ReturnType<Api['invoke']>>, { kind: 'copies' }>

interface Props {
  ctx: PluginContext
  busy: boolean
  history?: CopyHistory
  send: (action: 'copies' | 'export' | 'recheckCopy', digest: string, covers: boolean) => void
}

const evidence = { saved: '上次核对一致', pending: '待原手机核对', missing: '上次未找到目录', changed: '原副本内容不符' }
const issues = { partial: '上次仅见临时文件', incomplete: '上次未找到目标图片', changed: '上次核对内容不符' }
const timestamp = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

function copyStatus(row: CopyHistory['copies'][number]) {
  if (!row.issue) { return evidence[row.status] }

  return row.status === 'pending' ? evidence.pending + ' · ' + issues[row.issue] : issues[row.issue]
}

export function CopyList({ copies }: CopyHistory) {
  if (!copies.length) { return <p role="status">没有这张图的近期传输记录。</p> }

  return <div className="space-y-1">
    <p>仅显示本机近期记录。手机上的文件可能已移动或删除。</p>
    <ul aria-label="各手机传输记录" className="space-y-1">
      {copies.map(row => <li key={row.label}>
        {row.current ? '当前手机' : '手机'} {row.label} · {row.channel === 'wifi' ? 'Wi-Fi' : 'USB'} · {copyStatus(row)}
        <span className="ml-2 text-muted-foreground">{timestamp.format(row.checked)}</span>
      </li>)}
    </ul>
  </div>
}

export function AndroidAsset({ ctx, busy, send, history }: Props) {
  const [query, setQuery] = useState<{ covers: boolean; before?: string }>()
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState(false)
  const [selected, setSelected] = useState<ImageRow>()
  const record = selected && history?.digest === selected.id ? history : undefined
  const prior = record?.copies.some(row => row.current && (row.status === 'saved' || row.status === 'changed'))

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
      {record && <CopyList {...record} />}
      <p>{prior ? '仅检查原副本的路径和图片摘要，不重复传图。' :
        '原图保存到下载目录，其他应用可能读取图片和拍摄信息。已有记录时只核对原副本。'}</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => send('copies', selected.id, query.covers)} size="sm" variant="outline">查看各手机记录</Button>
        <Button disabled={busy} onClick={() => send(prior ? 'recheckCopy' : 'export', selected.id, query.covers)} size="sm">
          {prior ? '仅核对原副本' : '核对并导出原图'}
        </Button>
      </div>
    </>}
  </div>
}
