import { Button, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

export interface Observation {
  surface: 'web' | 'android'
  source?: string
  received: string
}

const labels = {
  linked: '已关联网页通知',
  waiting: '等待网页原通知',
  manual: '缺少评论编号，需人工核对',
  conflict: '笔记编号不一致，需人工核对'
}

interface Reference {
  id: string
  message?: string
  post: string
  comment: string
  source: string
  state: keyof typeof labels
  received: string
}

interface ReferencePage {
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

  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setError('')
    setRemoving('')

    if (!open) { return }

    void ctx.rest<ReferencePage>('/messages/phone-observations?before=' + before).then(
      data => { if (!controller.signal.aborted) { setPage({ ctx, data, signal: controller.signal }) } },
      () => { if (!controller.signal.aborted) { setError('手机线索读取失败，请检查当前业务和小红书登录状态。') } }
    )

    return () => controller.abort()
  }, [ctx, before, revision, open])

  const remove = async (id: string) => {
    if (removing || !page || page.ctx !== ctx) { return }
    const { signal } = page
    setRemoving(id)
    setError('')

    try {
      await ctx.rest('/messages/phone-observations', { method: 'POST', body: { action: 'withdraw', id } })

      if (!signal.aborted) { refresh() }
    } catch {
      if (!signal.aborted) { setError('撤回结果尚未确认，请刷新核对。') }
    } finally {
      if (!signal.aborted) { setRemoving('') }
    }
  }

  const data = page?.ctx === ctx ? page.data : undefined

  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-medium">手机线索 · 小红书公开评论</summary>
    {open && <div className="mt-2 space-y-2 text-sm">
      <p>只列出当前主题的手机分享。接收网页通知后，笔记与评论编号都匹配才会关联。撤回只移除该条手机线索，原消息和处理记录仍保留。</p>
      <Button disabled={!!removing} onClick={() => { setBefore(0); refresh() }} size="sm" variant="outline">刷新手机线索</Button>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">正在读取手机线索…</p>}
      {data && !data.items.length && <p>当前页暂无手机线索。</p>}
      {data?.items.map(item => <div className="flex flex-wrap items-center justify-between gap-2" key={item.id}>
        <div className="min-w-0 break-all">
          <p>{labels[item.state]} · 手机 {item.source} · {formatTimestamp(item.received)}</p>
          <p className="text-xs text-muted-foreground">笔记 {item.post} · 评论 {item.comment || '未提供'}</p>
        </div>
        <div className="flex gap-2">
          {item.message && <Button onClick={() => openMessage(item.message!)} size="sm" variant="outline">查看原消息</Button>}
          <Button disabled={!!removing} onClick={() => void remove(item.id)} size="sm" variant="ghost">撤回线索</Button>
        </div>
      </div>)}
      {data?.next && <Button disabled={!!removing} onClick={() => setBefore(data.next!)} size="sm" variant="ghost">更早的手机线索</Button>}
    </div>}
  </details>
}

export function ObservationList({ items }: { items?: Observation[] }) {
  if (!items?.length) { return null }

  return <div className="space-y-1 text-xs text-muted-foreground">
    <p>来源记录 · {items.length} 个来源，共用一条消息和处理记录</p>
    {items.map(item => <p key={item.surface + item.source}>
      {item.surface === 'web' ? '网页通知' : '手机分享 ' + item.source} · {formatTimestamp(item.received)}
    </p>)}
  </div>
}
