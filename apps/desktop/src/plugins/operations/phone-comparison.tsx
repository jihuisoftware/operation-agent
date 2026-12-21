import { Button, ConfirmDialog, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

export interface Comparison {
  review: string
  comment?: string
  changed?: boolean
}

interface Candidate {
  message: string
  comment: string
  review: string
  received: string
  text: string
}

interface Options {
  items: Candidate[]
  next: number | null
}

interface Props {
  ctx: PluginContext
  id: string
  post: string
  label: string
  note: Comparison
  signal: AbortSignal
  refresh: () => void
}

const endpoint = '/messages/phone-observations'

export function PhoneComparison({ ctx, id, post, label, note, signal, refresh }: Props) {
  const [page, setPage] = useState<Options>()
  const [selected, setSelected] = useState<Candidate>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = async (before?: number) => {
    if (busy || signal.aborted) {return}
    setBusy(true)
    setError('')
    setPage(undefined)

    try {
      const body = { action: 'compare_options', id, review: note.review, ...(before ? { before } : {}) }
      const result = await ctx.rest<Options>(endpoint, { method: 'POST', body })

      if (!signal.aborted) {setPage(result)}
    } catch {
      if (!signal.aborted) {setError('无法读取网页评论。请检查登录和接收权限，再刷新手机线索。')}
    } finally {
      if (!signal.aborted) {setBusy(false)}
    }
  }

  const record = async (item?: Candidate) => {
    if (busy || signal.aborted || (item && !page?.items.includes(item))) {return}
    setBusy(true)
    setSelected(undefined)
    setPage(undefined)

    try {
      const body = item
        ? { action: 'remember_comparison', id, message: item.message, review: item.review }
        : { action: 'clear_comparison', id, review: note.review }

      const result = await ctx.rest<{ state: string }>(endpoint, { method: 'POST', body })

      if (result?.state !== (item ? 'compared' : 'cleared')) {throw new Error('核对结果未确认')}

      if (!signal.aborted) {refresh()}
    } catch {
      if (!signal.aborted) {
        setError('对照结果未确认。请刷新手机线索，核对网页原文和已保存的记录。')
        setBusy(false)
      }
    }
  }

  if (error) {return <p className="w-full" role="alert">{error}</p>}

  if (busy) {return <p className="w-full" role="status">正在核对手机线索…</p>}

  if (note.comment || note.changed) {
    return <div className="flex w-full flex-wrap items-center gap-2">
      <p className="break-all">{note.changed ? '原评论已变化或不可用，请撤销后重新对照。' : `已人工对照评论 ${note.comment}，未关联网页通知。`}</p>
      <Button aria-label={'撤销对照 · ' + label} onClick={() => void record()} size="sm" variant="outline">撤销对照</Button>
    </div>
  }

  if (!page) {
    return <Button aria-label={'对照同笔记评论 · ' + label} onClick={() => void load()} size="sm" variant="outline">对照同笔记评论</Button>
  }

  return <section aria-label={'对照同笔记评论 · ' + label} className="w-full space-y-2">
    <p>请对照手机上的原评论。即使只有一条，也需自行确认。记录仅供查阅，不会关联通知或回复。</p>
    {!page.items.length && <p role="status">暂无带原生编号的同笔记评论。请先接收平台通知，再刷新手机线索。</p>}
    {page.items.map(item => <div className="space-y-1" key={item.message}>
      <p className="break-all text-xs text-muted-foreground">评论 {item.comment} · 接收于 {formatTimestamp(item.received)}</p>
      <p className="max-h-40 overflow-y-auto whitespace-pre-wrap break-words" dir="auto">{item.text || '通知缺少原文，无法对照'}</p>
      <Button aria-label={'选择评论 ' + item.comment} disabled={!item.text.trim()} onClick={() => setSelected(item)}
        size="sm" variant="outline">选择此条</Button>
    </div>)}
    {page.next && <Button onClick={() => void load(page.next!)} size="sm" variant="ghost">更早的评论</Button>}
    <Button onClick={() => setPage(undefined)} size="sm" variant="ghost">收起对照</Button>
    {selected && <ConfirmDialog confirmLabel="记录对照"
      description={`${label} · 笔记 ${post} · 评论 ${selected.comment}。仅在这条手机线索中记录，可随时撤销。不会授权回复。`}
      dismissOnConfirm onClose={() => setSelected(undefined)} onConfirm={() => void record(selected)}
      open title="已对照手机上的原评论？" />}
  </section>
}
