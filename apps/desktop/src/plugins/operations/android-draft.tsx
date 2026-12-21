import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

export interface DraftChoice {
  id: string
  revision: string
  trial?: true
}

interface Card {
  id: string
  title: string
  content_revision: string
}

interface Page {
  compact: boolean
  content: Card[]
  next?: string
}

interface Props {
  ctx: PluginContext
  busy: boolean
  send: (choice: DraftChoice) => void
}

interface ReceiveProps {
  busy: boolean
  version: string
  receive: () => void
}

export function ReceiveMark({ busy, version, receive }: ReceiveProps) {
  return <section aria-label="手机审稿反馈" className="space-y-2">
    <p>稿件版本 {version} · 在手机上轻点标题或正文中的一行，选择一项建议，再点「允许电脑接收这条建议」。</p>
    <Button disabled={busy} onClick={receive} size="sm" variant="outline">接收手机修改建议</Button>
  </section>
}

export function AndroidDraft({ ctx, busy, send }: Props) {
  const [query, setQuery] = useState<{ before?: string }>()
  const [page, setPage] = useState<Page>()
  const [selected, setSelected] = useState('')
  const [error, setError] = useState(false)
  const card = page?.content.find(item => item.id === selected)

  useEffect(() => {
    if (!query) {return}
    let active = true

    const path = '/library/content?filter=drafts&compact=true' +
      (query.before ? '&before=' + encodeURIComponent(query.before) : '')

    void ctx.rest<Page>(path).then(data => {
      if (!data.compact) {throw new Error('请更新后台')}

      if (active) {
        setPage({ ...data, content: data.content.filter(item => item.title && item.content_revision) })
      }
    }).catch(() => { if (active) { setError(true) } })

    return () => {active = false}
  }, [ctx, query])

  function load(next?: { before?: string }) {
    setError(false)
    setPage(undefined)
    setSelected('')
    setQuery(next)
  }

  if (!query) {
    return <Button disabled={busy} onClick={() => load({})} size="sm" variant="outline">在手机预览稿件</Button>
  }

  return <section aria-label="手机预览稿件" className="space-y-2">
    <p>打开第 5 至 7 版「营运收件」，点「在手机预览电脑稿件」并允许接收一次。仅发送标题和正文，失焦或显示 90 秒后清空。第 6 版起可标记修改建议。</p>
    <p>请先核对原稿，不要传输私密信息。预览不会审核或发布。</p>
    {error && <p role="alert">未能读取待审核稿件，请刷新。</p>}
    {!page && !error && <p role="status">正在读取稿件…</p>}
    {page && (page.content.length ? (
      <label className="flex flex-col gap-1">
        待审核稿件
        <select aria-label="待审核稿件" className="max-w-full rounded border bg-background p-2" disabled={busy}
          onChange={event => setSelected(event.target.value)} value={selected}>
          <option value="">选择一篇稿件</option>
          {page.content.map(item => <option key={item.id} value={item.id}>{item.title} · {item.content_revision.slice(0, 8)}</option>)}
        </select>
      </label>
    ) : <p>当前页没有待审核稿件。</p>)}
    <div className="flex flex-wrap gap-2">
      <Button disabled={!card || busy} onClick={() => {
        if (card) {send({ id: card.id, revision: card.content_revision })}
      }} size="sm">在手机预览文字</Button>
      {page?.next && <Button disabled={busy} onClick={() => load({ before: page.next })} size="sm" variant="outline">更早稿件</Button>}
      <Button disabled={busy} onClick={() => load({})} size="sm" variant="outline">刷新稿件</Button>
      <Button disabled={busy} onClick={() => load()} size="sm" variant="ghost">收起选稿</Button>
    </div>
  </section>
}
