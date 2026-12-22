import { Button, ConfirmDialog, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { PhoneArticleMaterial } from './phone-article-material'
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
  supports_reuse?: boolean
  account: string
  topic?: string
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
  phone?: number
  sequence?: number
  route?: string | null
  state: keyof typeof labels
  received: string
  source_id?: string
}

interface Review {
  items: Entry[]
  expired_snapshot?: string
}

interface ExpiredSelection {
  snapshot: string
  count: number
}

function shareLabel(item: Entry) {
  const number = item.phone && item.sequence ? `手机 ${item.phone} · 线索 ${item.sequence}` : ''
  const route = item.route ? '/' + item.route + '/' : ''

  return [item.name, number, route].filter(Boolean).join(' · ')
}

function withdrawalPrompt(selection: Entry | ExpiredSelection) {
  if ('snapshot' in selection) {
    return {
      title: '清理过期手机文章线索？', confirmLabel: '确认清理',
      description: `撤回当前主题和账号下各网站的 ${selection.count} 条过期线索。网页资料和其他线索都会保留。清理后无法恢复。`
    }
  }

  return {
    title: '撤回手机文章线索？', confirmLabel: '确认撤回',
    description: `撤回「${shareLabel(selection)}」在 ${formatTimestamp(selection.received)} 的分享记录，保留网页资料和其他线索。`
  }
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
  const [review, setReview] = useState<Review>()
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState<Entry | ExpiredSelection>()
  const [material, setMaterial] = useState<{ ctx: PluginContext; item: Entry }>()
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const { account, count, epoch } = info

  const expired = review?.expired_snapshot ? {
    snapshot: review.expired_snapshot, count: review.items.filter(item => item.state === 'expired').length
  } : undefined

  useEffect(() => {
    if (!open) {return}
    let current = true

    setError('')
    setReview(undefined)
    void ctx.rest<Review>(path, { method: 'POST', body: { account, epoch, action: 'list' } })
      .then(result => { if (current) {setReview(result)} })
      .catch(reason => { if (current) {setError(String(reason))} })

    return () => { current = false }
  }, [account, count, ctx, epoch, open, revision])

  function closeMaterial(changed: boolean) {
    setMaterial(undefined)

    if (changed) { refresh() }
  }

  async function withdraw(selection: Entry | ExpiredSelection) {
    setBusy(true)

    try {
      const request = 'snapshot' in selection
        ? { action: 'withdraw_expired', snapshot: selection.snapshot }
        : { action: 'withdraw', id: selection.id }

      await ctx.rest(path, { method: 'POST', body: { account, epoch, ...request } })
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
      <p>手机和线索按当前主题、账号和网站分别编号，可对照接收时的提示。网址相同只表示分享过这个链接，正文来自已确认的网页资料。</p>
      <Button disabled={busy} onClick={() => setRevision(n => n + 1)} size="sm" variant="outline">刷新线索</Button>
      {expired && <Button disabled={busy} onClick={() => setConfirm(expired)} size="sm" variant="ghost">
        清理 {expired.count} 条过期线索
      </Button>}
      {error && <p role="alert">{error}</p>}
      {!review && !error && <p role="status">正在核对手机线索…</p>}
      {review?.items.map(item => (
        <div className="flex flex-wrap items-center gap-2 border-t pt-2" key={item.id}>
          <span>{shareLabel(item)} · {formatTimestamp(item.received)} · {labels[item.state]}</span>
          {item.state === 'linked' && item.source_id && (
            <Button disabled={busy} onClick={() => select(item.source_id!)} size="sm" variant="link">查看匹配资料</Button>
          )}
          {info.supports_reuse && item.state === 'linked' && item.source_id && item.route &&
            <Button aria-label={'核对长期复用 · ' + shareLabel(item)} disabled={busy}
              onClick={() => setMaterial({ctx, item})} size="sm" variant="outline">核对长期复用</Button>}
          <Button aria-label={item.sequence ? '撤回线索 · ' + shareLabel(item) : undefined}
            disabled={busy} onClick={() => setConfirm(item)} size="sm" variant="ghost">撤回线索</Button>
        </div>
      ))}
      {open && material?.ctx === ctx && material.item.source_id && review?.items.includes(material.item) &&
        <PhoneArticleMaterial account={account} close={closeMaterial} ctx={ctx} epoch={epoch}
          id={material.item.id} key={material.item.id} label={shareLabel(material.item)}
          source={material.item.source_id} />}
      {confirm && <ConfirmDialog {...withdrawalPrompt(confirm)} dismissOnConfirm
        onClose={() => setConfirm(undefined)} onConfirm={() => void withdraw(confirm)} open />}
    </details>
  )
}
