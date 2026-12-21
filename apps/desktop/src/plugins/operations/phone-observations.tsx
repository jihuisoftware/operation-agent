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
  reply_state?: 'phone' | 'done' | 'check' | 'assigned' | 'verified'
  reply_phone?: number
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
          {item.reply_state && <p className="text-xs">{{
            assigned: `手机 ${item.reply_phone} 正在处理 · 网页已暂停此条通知`,
            verified: '网页已核对相同回复 · 原通知已办结',
            phone: '已登记手机回复 · 原通知已办结', done: '原通知已处理', check: '已有处理记录，请先核对原消息'
          }[item.reply_state]}</p>}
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

interface ReplyDevice {
  web_check?: {state:'ready' | 'unknown'; review:string; edited?:boolean; disconnected?: boolean} | {state:'checking'}
  edited?: boolean
  can_return?: boolean
  previewed?: boolean
  displayed?: boolean
  preview_available?: boolean
  phone: number
  sequence: number
  review: string
}

export interface PhoneReplyOffer {
  post: string
  comment: string
  review: string
  choices?: ReplyDevice[]
  assigned?: ReplyDevice
}

const outcomes = {record_reply: 'handled', assign_reply: 'phone_assigned', return_reply: 'phone_returned', verify_reply:'checking'}

export interface PhoneReplyRequest {
  action: keyof typeof outcomes
  review: string
}

export async function recordPhoneReply(ctx: PluginContext, message: string, request: PhoneReplyRequest) {
  if (!request.review) { throw new Error('请重新读取原消息') }

  const result = await ctx.rest<{state: string; message: string}>('/messages/phone-observations', {
    method: 'POST', body: { action: request.action, message, review: request.review }
  })

  if (result?.state !== outcomes[request.action] || result.message !== message) { throw new Error('未确认登记') }
}

interface PhoneReplyProps {
  refresh: () => void
  account: string
  text: string
  offer: PhoneReplyOffer
  busy: boolean
  confirm: (request: PhoneReplyRequest) => void
}

export function PhoneReply({ account, text, offer, busy, confirm, refresh }: PhoneReplyProps) {
  const [choice, setChoice] = useState<{request: PhoneReplyRequest; label: string; title: string; note: string}>()
  const assigned = offer.assigned
  const check = assigned?.web_check
  const target = `账号 ${account} · 笔记 ${offer.post} · 原评论 ${offer.comment}「${text}」。`

  if (check?.state === 'checking') {
    return <div className="space-y-2">
      <p>网页正在核对原评论，请保持执行窗口在线，暂勿重复回复。</p>
      <Button disabled={busy} onClick={refresh} size="sm" variant="outline">刷新核对结果</Button>
    </div>
  }

  return <div className="flex flex-wrap items-center gap-2">
    {assigned && <p className="basis-full text-sm">{label(assigned)} 已接手。请在原手机核对结果，不确定时保留接手状态。</p>}
    {check?.state === 'unknown' && <p>{check.disconnected
      ? '上次核对窗口已断开。请保留手机接手状态，重新核对原评论，切勿重复回复。'
      : '网页尚未确认相同回复。请在原手机核对，未找到不代表未发送。'}</p>}
    {assigned?.edited && check && <p>已使用手机填写的实际回复摘要。若回复有变化，请在接手手机重新填写并核对。</p>}
    {check && <Button disabled={busy} onClick={() => setChoice({
      request:{action:'verify_reply',review:check.review}, label:'确认只读核对', title:'在网页核对这条回复？',
      note:`将打开网页通知，只检查本账号在原评论下是否已有与${check.edited ? '手机填写的文字' : '预览'}一致的回复。匹配后办结，不匹配时保留手机接手状态。不会发送、点赞或重试。`
    })} size="sm" variant="outline">网页只读核对回复</Button>}
    {assigned?.preview_available && <p>可在「连接手机」选择接手手机，单独确认预览已审核回复。</p>}
    {assigned?.previewed && <p>{assigned.displayed
      ? '已核对手机显示回执。请另行核对平台是否已回复。'
      : '仅登记了传送请求，尚未确认显示。原预览仍在前台时，可在「连接手机」只核对回执。'}</p>}
    {assigned?.can_return === false && <p>两分钟后重新打开原消息，确认手机预览已清空再交还。</p>}
    {!assigned && offer.choices?.map(item => <Button disabled={busy} key={item.sequence} onClick={() => setChoice({
      request:{action:'assign_reply',review:item.review}, label:`确认交给手机 ${item.phone}`, title:`由手机 ${item.phone} 人工回复？`,
      note:`${label(item)}。确认成功后网页会停止执行这条通知的方案。请等电脑显示已接手，再去手机操作。不会自动发消息或传送文字。`
    })} size="sm" variant="outline">交给手机 {item.phone} 回复</Button>)}
    <Button disabled={busy} onClick={() => setChoice({
      request:{action:'record_reply',review:offer.review}, label:'确认已回复并办结', title:'已用手机回复这条评论？',
      note:'请先在手机核实回复已出现。确认后本地办结，网页不再执行这条通知的方案，也不会代发回复。结果不确定时请取消。'
    })} size="sm" variant="outline">登记手机已回复</Button>
    {assigned && assigned.can_return !== false && <Button disabled={busy} onClick={() => setChoice({
      request:{action:'return_reply',review:assigned.review}, label:'确认已核实未回复', title:'交还网页重新审核？',
      note:`请核实手机 ${assigned.phone} 已停止处理，平台没有发出或等待发送的回复。原方案作废，交还后请重新生成并审核。结果不确定时请取消。`
    })} size="sm" variant="ghost">确认未发并交还网页</Button>}
    {choice && <ConfirmDialog confirmLabel={choice.label} description={target + choice.note} dismissOnConfirm
      onClose={() => setChoice(undefined)} onConfirm={() => confirm(choice.request)} open title={choice.title} />}
  </div>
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
