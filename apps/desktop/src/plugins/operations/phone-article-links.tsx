import { Button, ConfirmDialog, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { ManualPlatform } from './workspace-state'

interface PickerProps {
  busy: boolean
  pages: ManualPlatform[]
  receive: (site: string) => void
}

export function ArticlePicker({ busy, pages, receive }: PickerProps) {
  const [site, setSite] = useState('')
  const available = pages.filter(item => item.url.startsWith('https://'))

  if (!available.length) {return null}

  return (
    <details className="space-y-2">
      <summary className="cursor-pointer font-medium">接收手机公开文章</summary>
      <p>先在电脑验证网站的搜索和正文步骤。手机分享单个公开文章网址给新版「营运收件」，点「允许电脑核对公开文章」。</p>
      <p>只核对网址摘要，不读取手机正文。尚未保存的文章，请在 24 小时内从网页确认入库。</p>
      <label className="flex flex-wrap items-center gap-2">
        正文所属网站
        <select className="rounded border bg-background p-2" disabled={busy} onChange={e => setSite(e.target.value)} value={site}>
          <option value="">选择手动平台</option>
          {available.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <Button disabled={busy || !available.some(item => item.id === site)} onClick={() => receive(site)} size="sm">
        核对手机文章
      </Button>
    </details>
  )
}

export interface ArticleSummary {
  account: string
  epoch: number
  count: number
}

const labels = {
  waiting: '等待从网页确认保存原文',
  linked: '已匹配网址',
  unavailable: '资料暂不可用',
  expired: '已过期，请重新分享'
}

interface Entry {
  id: string
  name: string
  state: keyof typeof labels
  received: string
  source_id?: string
}

interface Props {
  ctx: PluginContext
  info: ArticleSummary
  select: (id: string) => void
  refresh: () => void
}

const path = '/workspaces/phone-articles'

export function PhoneArticleLinks({ ctx, info, select, refresh }: Props) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<Entry[]>()
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState<Entry>()
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const { account, count, epoch } = info

  useEffect(() => {
    if (!open) {return}
    let current = true

    setError('')
    setItems(undefined)
    void ctx.rest<{ items: Entry[] }>(path, { method: 'POST', body: { account, epoch, action: 'list' } })
      .then(result => { if (current) {setItems(result.items)} })
      .catch(reason => { if (current) {setError(String(reason))} })

    return () => { current = false }
  }, [account, count, ctx, epoch, open, revision])

  async function withdraw(item: Entry) {
    setBusy(true)

    try {
      await ctx.rest(path, { method: 'POST', body: { account, epoch, action: 'withdraw', id: item.id } })
      setRevision(n => n + 1)
      refresh()
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="space-y-2 text-sm" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer">手机文章线索 · {count} 条</summary>
      <p>网址相同只能说明手机分享过这个链接。正文来自已确认的网页资料。过期或不再使用的线索可单独撤回。</p>
      <Button disabled={busy} onClick={() => setRevision(n => n + 1)} size="sm" variant="outline">刷新线索</Button>
      {error && <p role="alert">{error}</p>}
      {!items && !error && <p role="status">正在核对手机线索…</p>}
      {items?.map(item => (
        <div className="flex flex-wrap items-center gap-2 border-t pt-2" key={item.id}>
          <span>{item.name} · {formatTimestamp(item.received)} · {labels[item.state]}</span>
          {item.state === 'linked' && item.source_id && (
            <Button disabled={busy} onClick={() => select(item.source_id!)} size="sm" variant="link">查看匹配资料</Button>
          )}
          <Button disabled={busy} onClick={() => setConfirm(item)} size="sm" variant="ghost">撤回线索</Button>
        </div>
      ))}
      {confirm && <ConfirmDialog confirmLabel="确认撤回"
        description={`撤回「${confirm.name}」在 ${formatTimestamp(confirm.received)} 的手机分享记录，保留已保存的网页资料。`}
        dismissOnConfirm onClose={() => setConfirm(undefined)} onConfirm={() => void withdraw(confirm)}
        open title="撤回手机文章线索？" />}
    </details>
  )
}
