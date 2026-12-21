import { Button, ConfirmDialog, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { type Comparison, PhoneComparison } from './phone-comparison'

interface PhoneLabel {
  source?: string
  phone?: number
  sequence?: number
}

function label(item: PhoneLabel) {
  return item.phone && item.sequence ? `手机 ${item.phone} · 线索 ${item.sequence}` : `手机分享 ${item.source ?? ''}`
}

export interface Observation extends PhoneLabel {
  surface: 'web' | 'android'
  received: string
}

const labels = {
  linked: '已关联网页通知',
  waiting: '等待网页原通知',
  manual: '缺少评论编号，需人工核对',
  conflict: '笔记编号不一致，需人工核对'
}

interface Reference extends PhoneLabel {
  comparison?: Comparison
  id: string
  message?: string
  post: string
  comment: string
  state: keyof typeof labels
  received: string
}

interface ReferencePage {
  review?: string
  items: Reference[]
  next: number | null
}

interface Props {
  ctx: PluginContext
  revision: number
  openMessage: (id: string) => void
  refresh: () => void
}

export function PhoneObservations({ platform, source, ...props }: Props & { platform: string; source: string }) {
  if ((platform && platform !== 'xiaohongshu') || (source && source !== 'reply')) { return null }

  return <PhoneList {...props} />
}

function PhoneList({ ctx, revision, openMessage, refresh }: Props) {
  const [open, setOpen] = useState(false)
  const [before, setBefore] = useState(0)
  const [page, setPage] = useState<{ data: ReferencePage; ctx: PluginContext; signal: AbortSignal }>()
  const [error, setError] = useState('')
  const [removing, setRemoving] = useState('')
  const [selection, setSelection] = useState<Reference>()

  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setError('')
    setRemoving('')
    setSelection(undefined)

    if (!open) { return }

    void ctx.rest<ReferencePage>('/messages/phone-observations?before=' + before).then(
      data => { if (!controller.signal.aborted) { setPage({ ctx, data, signal: controller.signal }) } },
      () => { if (!controller.signal.aborted) { setError('手机线索读取失败，请检查当前业务和小红书登录状态。') } }
    )

    return () => controller.abort()
  }, [ctx, before, revision, open])

  const remove = async (item: Reference) => {
    if (removing || !page || page.ctx !== ctx || page.signal.aborted || !page.data.items.includes(item)) { return }
    const { signal } = page
    const { id } = item
    setRemoving(id)
    setError('')

    try {
      const { review } = page.data

      if (item.phone && !review) { throw new Error('请刷新手机线索') }
      const body = { action: 'withdraw', id, ...(review ? { review } : {}) }
      const result = await ctx.rest<{ state: string }>('/messages/phone-observations', { method: 'POST', body })

      if (result?.state !== 'withdrawn') { throw new Error('撤回未确认') }

      if (!signal.aborted) { refresh() }
    } catch {
      if (!signal.aborted) {
        setPage(undefined)
        setError('撤回结果尚未确认，请刷新核对。')
      }
    } finally {
      if (!signal.aborted) { setRemoving('') }
    }
  }

  const data = page?.ctx === ctx ? page.data : undefined
  const selected = selection && data?.items.includes(selection) ? selection : undefined

  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-medium">手机线索 · 小红书公开评论</summary>
    {open && <div className="mt-2 space-y-2 text-sm">
      <p>手机和线索按当前主题和收件账号编号。接收网页通知后，笔记与评论编号都匹配才会关联。撤回会保留原消息和处理记录。</p>
      <Button disabled={!!removing} onClick={() => { setBefore(0); refresh() }} size="sm" variant="outline">刷新手机线索</Button>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">正在读取手机线索…</p>}
      {data && !data.items.length && <p>当前页暂无手机线索。</p>}
      {data?.items.map(item => <div className="flex flex-wrap items-center justify-between gap-2" key={item.id}>
        <div className="min-w-0 break-all">
          <p>{item.comparison?.comment ? '缺少评论编号' : labels[item.state]} · {label(item)} · {formatTimestamp(item.received)}</p>
          <p className="text-xs text-muted-foreground">笔记 {item.post} · 评论 {item.comment || '未提供'}</p>
        </div>
        <div className="flex gap-2">
          {item.message && <Button onClick={() => openMessage(item.message!)} size="sm" variant="outline">查看原消息</Button>}
          <Button aria-label={'撤回线索 · ' + label(item)} disabled={!!removing}
            onClick={() => setSelection(item)} size="sm" variant="ghost">撤回线索</Button>
        </div>
        {page && item.state === 'manual' && item.comparison && (
          <PhoneComparison ctx={ctx} id={item.id} key={item.comparison.review} label={label(item)}
            note={item.comparison} post={item.post} refresh={refresh} signal={page.signal} />
        )}
      </div>)}
      {data?.next && <Button disabled={!!removing} onClick={() => setBefore(data.next!)} size="sm" variant="ghost">更早的手机线索</Button>}
      {selected && <ConfirmDialog confirmLabel="确认撤回" description={`${label(selected)} · 笔记 ${selected.post} · 评论 ${selected.comment || '未提供'}。保留其他手机线索和网页原通知。`} dismissOnConfirm onClose={() => setSelection(undefined)}
        onConfirm={() => void remove(selected)}
        open title="撤回手机评论线索？" />}
    </div>}
  </details>
}

export function ObservationList({ items }: { items?: Observation[] }) {
  if (!items?.length) { return null }

  return <div className="space-y-1 text-xs text-muted-foreground">
    <p>来源记录 · {items.length} 个来源，共用一条消息和处理记录</p>
    {items.map(item => <p key={item.surface + (item.sequence ?? item.source)}>
      {item.surface === 'web' ? '网页通知' : label(item)} · {formatTimestamp(item.received)}
    </p>)}
  </div>
}
