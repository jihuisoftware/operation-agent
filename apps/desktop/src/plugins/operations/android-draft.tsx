import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

export interface DraftChoice {
  id: string
  revision: string
  trial?: true
  reply?: true
  receipt?: true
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

interface ReplyCard {
  checkOnly?: boolean
  id: string
  revision: string
  phone: number
  sequence: number
  title: string
  post: string
}

interface ReplyProps {
  ctx: PluginContext
  account: string
  epoch: number
  busy: boolean
  send: (choice: DraftChoice) => Promise<void>
}

export function AndroidReplyDraft({ctx, account, epoch, busy, send}: ReplyProps) {
  const [query, setQuery] = useState(0)
  const [page, setPage] = useState<{ctx: PluginContext; signal: AbortSignal; items: ReplyCard[]}>()
  const [error, setError] = useState('')
  const refresh = () => setQuery(value => value + 1)
  const items = page?.ctx === ctx ? page.items : undefined

  useEffect(() => {
    if (!query) {return}
    const controller = new AbortController()
    const {signal} = controller
    setPage(undefined)
    setError('')
    void ctx.rest<{items: ReplyCard[]; pending?: ReplyCard[]}>('/workspaces/phone-draft', {
      method:'POST', body:{action:'reply_list',account,epoch}
    }).then(result => {
      if (!signal.aborted) {
        const checks = (result.pending ?? []).map(row => ({...row, checkOnly:true}))
        setPage({ctx,signal,items:[...checks, ...result.items]})
      }
    }).catch(() => {
      if (!signal.aborted) {setError('无法读取回复列表，请检查当前业务、登录和评论收件权限。')}
    })

    return () => controller.abort()
  }, [ctx, account, epoch, query])

  async function preview(item: ReplyCard) {
    if (busy || !page || page.signal.aborted || !items?.includes(item)) {return}
    setPage(undefined)

    try {
      await send({id:item.id,revision:item.revision,reply:true,...(item.checkOnly ? {receipt:true} : {})})

      if (!page.signal.aborted) {refresh()}
    } catch {
      if (!page.signal.aborted) {setError('未确认显示结果，请核对接手手机和原通知，勿重复发送。')}
    }
  }

  if (!query) {return <Button disabled={busy} onClick={refresh} size="sm" variant="outline">预览已审核的评论回复</Button>}

  return <section aria-label="手机预览已审核回复" className="space-y-2">
    <p>只处理人工审核后交给手机的公开回复。首次传送时，在接手手机的第 8 至 10 版「营运收件」打开稿件预览，点「仅预览评论回复」。</p>
    {error && <p role="alert">{error}</p>}
    {!items && !error && <p role="status">正在核对回复和手机…</p>}
    {items?.length === 0 && <p>暂无可预览的回复。已请求传送的回复请在原通知核对。</p>}
    {items?.map(item => <div className="space-y-1" key={item.id}>
      <p className="break-all">手机 {item.phone} · 线索 {item.sequence} · 笔记 {item.post} · {item.title}</p>
      {item.checkOnly && <p>请保持原预览在前台。若已关闭，请直接核对手机和平台，不要重新开一次预览。</p>}
      <Button disabled={busy} onClick={() => void preview(item)} size="sm" variant="outline">
        {item.checkOnly ? '只核对手机显示回执' : '传到接手手机预览一次'}
      </Button>
    </div>)}
    <Button disabled={busy} onClick={refresh} size="sm" variant="ghost">刷新回复列表</Button>
  </section>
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
    <p>打开第 5 至 10 版「营运收件」，点「在手机预览电脑稿件」并允许接收一次。仅发送标题和正文，失焦或显示 90 秒后清空。第 6 版起可标记修改建议。</p>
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
