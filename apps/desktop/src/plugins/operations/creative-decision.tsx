import {
  Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
  formatTimestampMinute, type PluginContext
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

export interface DecisionOffer {
  action: 'decline' | 'restore' | 'rebind'
  revision: string
}

const labels = {
  decline: {
    button: '这条不发', prompt: '将这篇稿件放入「暂不发」？', confirm: '确认不发',
    detail: '保留原文和图片顺序，停止此稿的审核与分发。可在待审核页恢复。只记录本篇选择，不推断原因。'
  },
  restore: {
    button: '恢复到待审核', prompt: '恢复这篇稿件？', confirm: '确认恢复',
    detail: '恢复后需要重新核对素材和人工审核。不会恢复旧排期或自动发布。'
  },
  rebind: {
    button: '关联迁移的创作卡', prompt: '将创作卡重新关联到这篇稿件？', confirm: '确认关联',
    detail: '已核对原账号。请确认原稿的素材和真实观察仍可使用。保留原文、配图顺序和创作要求，关联后仍需人工审核。不会恢复旧排期或开启发布权限。'
  }
}

interface ChoiceProps {
  ctx: PluginContext
  id: string
  title: string
  offer: DecisionOffer
  done: () => void
}

export function DecisionButton({ ctx, id, title, offer, done }: ChoiceProps) {
  const [confirm, show] = useState(false)
  const [error, report] = useState('')
  const [busy, setBusy] = useState(false)
  const [request] = useState(() => crypto.randomUUID())
  const working = useRef(false)
  const label = labels[offer.action]

  async function choose() {
    if (working.current) { return }
    working.current = true
    setBusy(true)
    report('')

    try {
      await ctx.rest(`/content/${encodeURIComponent(id)}/decision`, {
        method: 'POST', body: { ...offer, request_id: request, confirmed: true }
      })
      show(false)
      done()
    } catch (reason) {
      report(String(reason))
    } finally {
      working.current = false
      setBusy(false)
    }
  }

  return <>
    <Button onClick={() => { show(true); report('') }} size="sm" variant="outline">
      {label.button}
    </Button>
    <Dialog onOpenChange={open => { if (!working.current) { show(open) } }} open={confirm}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{label.prompt}</DialogTitle>
          <DialogDescription>{label.detail}</DialogDescription>
        </DialogHeader>
        <p className="break-words text-sm font-medium">{title}</p>
        {error && <p role="alert">{error}</p>}
        <DialogFooter>
          <Button disabled={busy} onClick={() => show(false)} variant="ghost">取消</Button>
          <Button disabled={busy} onClick={() => void choose()}>{label.confirm}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </>
}

interface HeldItem {
  id: string
  work_name?: string
  title: string
  excerpt: string
  at: string
  decision_offer: DecisionOffer
}

interface Page {
  items: HeldItem[]
  more: boolean
}

interface HeldProps {
  ctx: PluginContext
  count: number
  refresh: () => Promise<unknown>
}

export function DeclinedWorks({ ctx, count, refresh }: HeldProps) {
  const [page, open] = useState(0)
  const [result, setResult] = useState<Page>()
  const [error, report] = useState('')
  const [attempt, reload] = useState(0)

  useEffect(() => {
    if (!page) { return }
    let live = true
    report('')
    setResult(undefined)
    void ctx.rest<Page>('/content/declined?page=' + page)
      .then(value => { if (live) { setResult(value) } })
      .catch(reason => { if (live) { report(String(reason)) } })

    return () => { live = false }
  }, [ctx, page, attempt, count])

  return <>
    <Button onClick={() => open(1)} variant="outline">暂不发 · {count}</Button>
    <Dialog onOpenChange={next => { if (!next) { open(0) } }} open={Boolean(page)}>
      <DialogContent bodyClassName="flex max-h-[85vh] flex-col" className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>暂不发的作品</DialogTitle>
          <DialogDescription>只显示当前主题和账号的稿件。恢复后需重新审核。</DialogDescription>
        </DialogHeader>
        {error && <p role="alert">{error} <Button onClick={() => reload(n => n + 1)} variant="link">重试</Button></p>}
        {!result && !error && <p role="status">正在读取…</p>}
        {result && !result.items.length && <p>这一页没有暂不发的稿件。</p>}
        <div className="min-h-0 divide-y overflow-y-auto">
          {result?.items.map(item => <article className="space-y-2 py-3" key={item.decision_offer.revision}>
            <h3 className="break-words font-medium">{item.work_name || item.title}</h3>
            {item.work_name && item.title !== item.work_name && <p className="break-words text-sm">公开标题 · {item.title}</p>}
            <p className="whitespace-pre-wrap break-words text-sm">{item.excerpt}</p>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs text-muted-foreground">{formatTimestampMinute(item.at)}</span>
              <DecisionButton ctx={ctx} done={() => { open(0); void refresh() }}
                id={item.id} offer={item.decision_offer} title={item.title} />
            </div>
          </article>)}
        </div>
        <DialogFooter>
          {page > 1 && <Button onClick={() => open(page - 1)} variant="outline">上一页</Button>}
          {result?.more && <Button onClick={() => open(page + 1)} variant="outline">下一页</Button>}
          <Button onClick={() => open(0)}>关闭</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </>
}
