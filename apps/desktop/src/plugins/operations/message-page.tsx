import { Button, Codicon, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'

import { useCommentRevision } from './comment-inbox'
import { ActionManager } from './management'
import { type BatchOperation, MessageBatchActions } from './message-batch-actions'
import { type FlowState, MessageReview, type Proposal, reviewStates, type ReviewSteps } from './message-review'
import { type Observation, ObservationList, PhoneObservations, PhoneReply, type PhoneReplyOffer, type PhoneReplyRequest, recordPhoneReply } from './phone-observations'
import { PlatformAppIcon } from './platform-app-icon'
import { PullMenu } from './pull-menu'
import { intakeOnly,type Platform, platforms, usePullPlatforms } from './pull-platforms'
import { readableError, webProblem } from './simple-problem'
import { SiteAnswerBook } from './site-answer-book'
import { CommentFilters, commentStatus, SiteCommentActions, siteComments, siteProgress } from './site-comment-actions'
import { DeliveryStatus, type SiteDelivery } from './site-delivery-panel'
import { SiteReply, type SiteReplyOffer } from './site-reply'
import { type SiteResult,SiteResults } from './site-reply-checks'
import { SourcePagination } from './source-pagination'
import { ThreadNote } from './thread-note'
import type { RecordRow } from './types'
import type { LostWindow } from './write-history'

const states: Record<string, string> = {
  attention: '待人工和人工处理中',
  auto: '待自动处理',
  manual: '待人工',
  working: '人工处理中',
  sending: '发送中',
  verify: '待核对',
  replied: '已回复',
  followed: '已回关',
  ignored: '已忽略',
  handled: '已处理',
  archived: '历史记录（只读）',
  transferred: '本主题已转交'
}

const statusTabs = [['', '全部'], ...Object.entries(reviewStates).map(([key, label]) => ['flow_' + key, label])]
const sources: Record<string, string> = { reply: '评论和 @', reaction: '赞和收藏', follow: '新增关注' }

function receiveError(reason: unknown) {
  const message = readableError(reason instanceof Error ? reason.message : String(reason))

  return webProblem(message) || message
}

function ReceiveHint({ selected, syncing }: { selected: Platform[]; syncing: boolean }) {
  if (syncing || !selected.includes('weibo')) {return null}

  return <p className="text-xs text-muted-foreground">
    微博仅接收通知。首次接收前，请到「运营平台」登录当前业务的微博账号。
  </p>
}

function MessageStatusTabs({ platform, source, state, disabled, select }: {
  platform: string
  source: string
  state: string
  disabled: boolean
  select: (value: string) => void
}) {
  if (siteComments(platform, source)) {return <CommentFilters disabled={disabled} select={select} state={state} />}

  if (intakeOnly(platform)) {return null}

  const primary = new Set(['', 'flow_generate', 'flow_review', 'flow_execute', 'flow_verify', 'flow_done'])
  const others = statusTabs.filter(([key]) => !primary.has(key))
  const extra = others.some(([key]) => key === state)

  return <nav aria-label="消息状态" className="flex flex-wrap items-center gap-1">
    {statusTabs.filter(([key]) => primary.has(key)).map(([value, label]) => (
      <Button aria-pressed={state === value} disabled={disabled} key={value} onClick={() => select(value)}
        size="sm" variant={state === value ? 'secondary' : 'ghost'}>
        {label}
      </Button>
    ))}
    <select aria-label="更多消息状态" className={extra ? 'rounded bg-secondary p-1 text-xs font-medium' : 'bg-transparent p-1 text-xs text-muted-foreground'}
      disabled={disabled} onChange={event => select(event.target.value)} value={extra ? state : ''}>
      <option disabled value="">更多状态</option>
      {others.map(([key, label])=><option key={key} value={key}>{label}</option>)}
    </select>
  </nav>
}

interface Message {
  site_results?:SiteResult[]
  site_delivery?: SiteDelivery
  site_reply?: SiteReplyOffer
  draft_state?: 'suggested' | 'question' | 'reviewed'
  lost_window?: LostWindow
  review_steps?: ReviewSteps
  phone_reply?: PhoneReplyOffer
  phone_recheck?: boolean
  web_recheck?: boolean
  observations?: Observation[]
  can_retry?: boolean
  flow_state?: FlowState | null
  proposal?: Proposal
  platform?: Platform
  platform_name?:string
  read_only?: boolean
  owner_topic?: string
  id: string
  kind: string
  target: string
  account: string
  text: string
  reason: string
  reply: string
  state: string
  revision: string
  platform_time?: string
  matching_terms?: string[]
  follow_disabled_reason?: string
  follows_me?: boolean
  already_following?: boolean
  action_id: string
  action?: RecordRow
  receipt?: Record<string, unknown>
  history?: { event: string; at: string; state?: string; text?: string; topic?: string; request?: { to?: string } }[]
}
interface Page {
  site_answers?:number
  items: Message[]
  total: number
  page: number
  total_pages: number
}

function InboxTitle({ page }: { page?: Page | null }) {
  return <h2 className="mr-auto text-sm font-medium">{page ? `共 ${page.total} 条通知` : '互动通知'}</h2>
}

export function MessagePage({ ctx }: { ctx: PluginContext }) {
  const [params, setParams] = useSearchParams()
  const platform = params.get('platform') || ''

  const source = params.get('source') === 'dm' ? '' : params.get('source') || '',
    state = statusFilter(params.get('state'), platform, source),
    selected = params.get('record') || ''

  const pageNumber = params.get('page') || '1'
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [batch, setBatch] = useState<BatchOperation | null>(null)
  const [syncing, setSyncing] = useState(false)
  const selection=usePullPlatforms(ctx)
  const commentRevision = useCommentRevision(selection.loginOwner, platform, source)
  const { selected: pullPlatforms, saving, error: saveError, localOnly, pages } = selection
  const [notice, setNotice] = useState('')
  const refresh = () => setRevision(n => n + 1)

  const receive = async () => {
    setSyncing(true)
    setNotice('')

    try {
      const results: string[] = []

      for (const id of pullPlatforms) {
        const name=pages.find(p=>p.id===id)?.name ?? '该平台'
        setNotice([...results,'正在读取内嵌'+name+'页的通知…'].join('；'))

        try {
          const counts = await ctx.rest<Record<string, number | string>>('/messages/sync-notifications', {
            method: 'POST', body: { platform: id }, timeoutMs: 420000
          })

          results.push(name + ' · ' + Object.entries(sources).filter(([key])=>counts[key]!==undefined).map(([key, label]) => label + ' ' + counts[key] + ' 条').join(' · '))

          if (counts.warning) {results.push(String(counts.warning))}
        } catch (reason) {
          results.push(name + '接收失败 · ' + receiveError(reason))
        }

        setNotice(results.join('；'))
      }
    } finally {
      setSyncing(false)
      refresh()
    }
  }

  const navigate = (key: string, value: string) =>
    setParams(previous => {
      const next = new URLSearchParams(previous)

      if (key !== 'record') {next.delete('record')}

      if ((key === 'platform' && (intakeOnly(value) || intakeOnly(platform))) ||
          (key === 'source' && intakeOnly(platform))) {next.delete('state')}

      next.delete('before')

      if (key !== 'record' && key !== 'page') {next.delete('page')}

      if (value) {next.set(key, value)}
      else {next.delete(key)}

      return next
    }, { preventScrollReset: key === 'record' })

  useEffect(() => { setPage(undefined) }, [ctx, platform, source, state, pageNumber])
  useEffect(() => {
    let live = true
    setError('')
    void ctx.rest<Page>('/messages?' + new URLSearchParams({ platform, source, state, page: pageNumber })).then(
      value => {
        if (live) {setPage(value)}
      },
      e => {
        if (live) {setError(String(e))}
      }
    )

    return () => {
      live = false
    }
  }, [ctx, platform, source, state, pageNumber, revision, commentRevision])

  const waiting = page?.items.some(row => ['review_queued', 'review_verify'].includes(row.state))
  useEffect(() => {
    if (!waiting) {return}

    const timer = window.setInterval(() => {
      if (!document.hidden) {setRevision(n => n + 1)}
    }, 5000)

    return () => window.clearInterval(timer)
  }, [waiting])

  return (
    <section aria-label="消息处理" className="space-y-4 px-5 py-3 text-sm">
      <header className="flex flex-wrap items-center gap-3">
        <InboxTitle page={page} />
        <div className="flex flex-wrap gap-3">
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          平台{' '}
          <select className="max-w-32 rounded bg-muted/60 px-2 py-1 text-foreground" disabled={!!batch} onChange={e => navigate('platform', e.target.value)} value={platform}>
            <option value="">全部</option>
            {pages.map(page => <option key={page.id} value={page.id}>{page.name}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          来源{' '}
          <select className="max-w-32 rounded bg-muted/60 px-2 py-1 text-foreground" disabled={!!batch} onChange={e => navigate('source', e.target.value)} value={source}>
            <option value="">全部</option>
            {Object.entries(sources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        </div>
        <div className="inline-flex items-center gap-0.5">
          <Button className="rounded-r-none" disabled={!!batch || saving || syncing || !pullPlatforms.length} onClick={() => void receive()} size="sm">{syncing ? '正在接收…' : '接收平台通知'}</Button>
          <PullMenu busy={syncing} selection={selection}/>
        </div>
        <SiteAnswerBook ctx={ctx} platform={platform} protocol={page?.site_answers} refresh={refresh} source={source} />
        {!intakeOnly(platform) && <MessageBatchActions
          busy={batch}
          complete={(operation, count) => {
            if (operation === 'generate' && count > 0) {navigate('state', 'flow_review')}

            if (operation === 'approve' && count > 0) {navigate('state', 'flow_execute')}

            if (operation === 'execute' && count > 0) {navigate('state', 'flow_executing')}
            refresh()
          }}
          ctx={ctx}
          disabled={syncing}
          platform={platform}
          report={setNotice}
          setBusy={setBatch}
          source={source}
          state={state}
        />}
      </header>
      <MessageStatusTabs disabled={!!batch} platform={platform} select={value => navigate('state', value)} source={source} state={state} />
      <PhoneObservations ctx={ctx} openMessage={id => navigate('record', id)} platform={platform}
        refresh={refresh} revision={revision} source={source} />
      {saving && <p className="text-xs text-muted-foreground" role="status">正在保存接收平台…</p>}
      {saveError && <p className="text-sm text-destructive" role="alert">{saveError}</p>}
      {localOnly && <p className="text-xs text-muted-foreground">当前后端尚不支持保存接收平台。请更新并重启后端，再勾选需要接收的平台。</p>}
      <ReceiveHint selected={pullPlatforms} syncing={syncing} />
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{readableError(error)}</p>}
      {!page && !error && <p role="status">正在读取消息…</p>}
      {page && <MessageRows detail={selected ? <MessageDetail ctx={ctx} embedded={page.items.some(row => row.id === selected)} id={selected} key={selected} listPolling={waiting} revision={revision+commentRevision} saved={refresh} /> : null} items={page.items} selected={selected}
        toggle={id => navigate('record', id)} />}
      {page && page.total_pages > 1 && <SourcePagination key={page.page} label="互动消息分页" onPageChange={value => navigate('page', String(value))} page={page.page}
        totalPages={page.total_pages} />}
    </section>
  )
}

interface MessageRowsProps {
  items: Message[]
  selected: string
  toggle: (id: string) => void
  detail: ReactNode
}

function MessageRows({ items, selected, toggle, detail }: MessageRowsProps) {
  return <>
    {selected && !items.some(row => row.id === selected) && detail}
    {items.length === 0 && <p>当前没有符合条件的消息。</p>}
    <div className="min-w-0">{items.map(row => (
      <div className="min-w-0 border-b border-(--ui-stroke-tertiary)" key={row.id}>
        <button
          aria-expanded={selected === row.id}
          className="block w-full min-w-0 rounded-md px-2 py-3 text-left hover:bg-muted/40 aria-expanded:bg-muted/40"
          onClick={() => toggle(selected === row.id ? '' : row.id)}
        >
          <span className="inline-flex items-center gap-1.5 align-middle text-sm font-medium">
            <PlatformAppIcon compact platform={row.platform || 'xiaohongshu'} />
            <span className={row.platform?.startsWith('manual-')?'':'sr-only'}>{row.platform_name||platforms[row.platform || 'xiaohongshu']||'自定义平台'}</span>
            {sources[row.kind] || '历史通知'}{messageStatus(row) && ' · ' + messageStatus(row)}
          </span>
          {row.platform_time && <span className="ml-3 text-xs text-muted-foreground">{row.platform_time}</span>}
          {row.read_only && <span className="ml-3 text-xs text-muted-foreground">由「{row.owner_topic}」处理</span>}
          <span className="float-right inline-flex text-muted-foreground"><Codicon name={selected === row.id ? 'chevron-up' : 'chevron-down'} /></span>
          <span className={'mt-1 block break-words text-(--ui-text-secondary) ' + (selected === row.id ? 'whitespace-pre-wrap' : 'line-clamp-2')}>{row.text || '历史记录缺少原文'}</span>
        </button>
        {selected === row.id && detail}
      </div>
    ))}</div>
  </>
}

function statusFilter(value: string | null, platform: string, source: string) {
  if (siteComments(platform, source)) {return siteProgress(value)}

  if (!value || intakeOnly(platform)) {return ''}

  if (Object.keys(reviewStates).some(key => value === 'flow_' + key)) {return value}

  const previous: Record<string, FlowState> = {
    attention: 'generate', auto: 'generate', manual: 'generate', working: 'generate', sending: 'verify',
    verify: 'verify', followed: 'done', replied: 'done', handled: 'done', ignored: 'done'
  }

  return previous[value] ? 'flow_' + previous[value] : ''
}

function messageStatus(row: Message) {
  if (row.state === 'phone_assigned') {return '手机处理中'}

  if (row.state === 'phone_returned') {return '手机已交还'}

  if (row.draft_state) {
    return { suggested: '草稿待复核', question: '需补充事实', reviewed: '草稿已复核' }[row.draft_state]
  }

  if (siteComments(row.platform, row.kind)) {return commentStatus(row.state)}

  if (intakeOnly(row.platform)) {return '仅接收'}

  if (row.kind === 'reaction') {return ''}

  return row.flow_state ? reviewStates[row.flow_state] : states[row.state]
}

function statusPrefix(row: Message) {
  const label = messageStatus(row)

  return label ? label + ' · ' : ''
}

function ReviewPanel({ row, busy, change }: { row: Message; busy: boolean; change: (op: string, value?: string) => Promise<void> }) {
  if (siteComments(row.platform, row.kind)) {
    if (row.read_only || row.action_id) {return null}

    if (row.site_delivery) {
      return <DeliveryStatus busy={busy} delivery={row.site_delivery} verify={() => void change(row.site_delivery?.state === 'cancelled' ? 'site_release' : 'site_verify')} />
    }

    return <SiteCommentActions busy={busy} change={change} key={row.id + row.revision} state={row.state} text={row.text}/>
  }

  if (!row.flow_state || !['reply','follow'].includes(row.kind)) {return null}
  const working = row.state === 'working'

  const takeover = !row.read_only && row.kind === 'reply' &&
    ['manual','auto','review_generate','review_pending','review_approved','working','needs_answer','follow_up','phone_returned'].includes(row.state)

  return <>
    {!working && <MessageReview busy={busy} canRetry={row.can_retry} change={change} handover={row.phone_recheck || row.web_recheck}
      lost={row.lost_window} proposal={row.proposal} readOnly={row.read_only} stage={row.flow_state} steps={row.review_steps} />}
    {takeover && <Button disabled={busy} onClick={()=>void change(working ? 'handle' : 'take')} variant="outline">
      {working ? '办结跟进' : '人工接手对话'}</Button>}
  </>
}

function MessageHeader({row,embedded}: {row:Message;embedded?:boolean}) {
  return (<>
          {embedded ? (
            <p className="text-sm text-muted-foreground">平台账号 · {row.account || '历史账号未知'}</p>
          ) : (
            <>
              <h3 className="flex items-center gap-1.5 font-medium">
                <PlatformAppIcon compact platform={row.platform || 'xiaohongshu'} />
                <span className={row.platform?.startsWith('manual-')?'':'sr-only'}>{row.platform_name||platforms[row.platform || 'xiaohongshu']||'自定义平台'}</span>
                {statusPrefix(row)}{row.account || '历史账号未知'}
              </h3>
              {row.platform_time && <p className="text-xs text-muted-foreground">{row.platform_time}</p>}
              <p className="whitespace-pre-wrap">{row.text || '历史记录缺少原文'}</p>
            </>
          )}
  </>)
}

interface NotificationActionsProps {
  refresh: () => void
  row: Message
  ctx: PluginContext
  busy: boolean
  change: (operation: string | PhoneReplyRequest, reply?: string) => Promise<void>
}

function NotificationActions({row,ctx,busy,change,refresh}: NotificationActionsProps) {
  return <>
    <ObservationList items={row.observations} />
    {(row.state === 'phone_assigned' || row.history?.some(h => ['phone_reply','phone_reply_verified'].includes(h.event))) &&
      <p className="text-xs text-muted-foreground">迁移核对编号 · {row.id.slice(0, 16)}</p>}
    {row.phone_reply && !row.read_only && <PhoneReply account={row.account} busy={busy}
      confirm={request => void change(request)} key={row.phone_reply.review} offer={row.phone_reply} refresh={refresh} text={row.text}/>}
    {!intakeOnly(row.platform) && row.kind==='reply' && !row.read_only && <ThreadNote ctx={ctx} id={row.id} key={row.account+row.id}/>}
    {row.read_only && <p className="text-muted-foreground">此消息由「{row.owner_topic}」处理，可切换到该主题办理。</p>}
    {!row.read_only && row.kind==='reply' && ['needs_answer','follow_up','review_pending'].includes(row.state) &&
      <AnswerField busy={busy} change={change} key={row.id+row.revision} row={row}/>}
    {!!row.site_reply && siteComments(row.platform, row.kind) && !row.read_only && !row.action_id &&
      ['manual','working','site_checking'].includes(row.state) && (
        <SiteReply busy={busy} comment={row.text} ctx={ctx}
          destination={(row.platform_name || platforms[row.platform!] || '自定义网站') + ' · ' + row.account} id={row.id}
          key={JSON.stringify([row.id, row.revision, row.site_reply.review, row.site_reply.state])}
          manual={row.state === 'manual'} offer={row.site_reply} refresh={refresh} revision={row.revision} site={row.platform!} />
    )}
    <ReviewPanel busy={busy} change={change} row={row} />
    {!row.read_only&&<SiteResults items={row.site_results}/>}
  </>
}

function MessageDetail({
  embedded,
  ctx,
  id,
  listPolling,
  revision,
  saved
}: {
  listPolling?: boolean
  embedded: boolean
  ctx: PluginContext
  id: string
  revision: number
  saved: () => void
}) {
  const [record, setRecord] = useState<{ row: Message; ctx: PluginContext; id: string }>()
  const row = record?.ctx === ctx && record.id === id ? record.row : undefined
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const [progressRevision, refreshProgress] = useState(0)

  // A scoped link can target a notification outside the current list page.
  useEffect(() => {
    const pendingDelivery = ['queued', 'checking'].includes(row?.site_delivery?.state ?? '')

    if (listPolling || (row?.flow_state !== 'executing' && !pendingDelivery) || row?.read_only || busy) { return }

    const timer = window.setInterval(() => {
      if (!document.hidden) { refreshProgress(value => value + 1) }
    }, 5000)

    return () => window.clearInterval(timer)
  }, [listPolling, row?.flow_state, row?.site_delivery?.state, row?.read_only, busy])
  useEffect(() => {
    setBusy(false)

    return () => pending.current?.abort()
  }, [ctx, id])
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setError('')
    void ctx.rest<Message>('/messages/' + encodeURIComponent(id)).then(
      r => {
        if (!signal.aborted) {setRecord({ row: r, ctx, id })}
      },
      e => {
        if (!signal.aborted) {setError(String(e))}
      }
    )

    return () => controller.abort()
  }, [ctx, id, revision, progressRevision])

  const change = async (operation: string | PhoneReplyRequest, value?:string) => {
    if (!row || busy) {return}
    const request = new AbortController()
    pending.current = request
    setBusy(true)

    try {
      if (typeof operation !== 'string') {
        await recordPhoneReply(ctx, row.id, operation)
      } else {
        await ctx.rest('/messages/' + encodeURIComponent(row.id), {
          method: 'POST',
          ...(operation === 'generate' ? { timeoutMs: 300000 } : {}),
          ...(['verify_review', 'retry_review'].includes(operation) ? { timeoutMs: 900000 } : {}),
          body: { operation, revision: row.revision, ...(operation === 'stop_preparation' ? {review:value} : {reply:value}) }
        })
      }

      if (!request.signal.aborted) {
        if (typeof operation !== 'string' || operation === 'stop_preparation' || siteComments(row.platform, row.kind)) { setRecord(undefined) }
        saved()
      }
    } catch (e) {
      if (request.signal.aborted) {return}

      if (typeof operation !== 'string') {
        setRecord(undefined)
        setError('手机回复登记结果未确认，请重新读取原消息，勿重复回复。')
      } else if (operation === 'stop_preparation') {
        setRecord(undefined)
        setError('结束结果未确认，请重新读取原通知，勿重复提交。')
      } else if (siteComments(row.platform, row.kind)) {
        setRecord(undefined)
        setError('本地处理结果未确认，请重新读取原消息核对进度。')
      } else {setError(String(e))}
    } finally {
      if (!request.signal.aborted) {setBusy(false)}
    }
  }

  return (
    <article aria-label="消息详情" className={embedded ? 'space-y-2 px-3 pb-3' : 'space-y-2 rounded border p-3'}>
      {!row && !error && <p role="status">正在读取详情…</p>}
      {error && <p role="alert">{readableError(error)}</p>}
      {!row && error && <Button disabled={busy} onClick={saved} size="sm" variant="outline">重新读取原消息</Button>}
      {row && (
        <>
          <MessageHeader embedded={embedded} row={row}/>
          <NotificationActions busy={busy} change={change} ctx={ctx} refresh={saved} row={row} />
          <FollowerFacts row={row} />
          {row.reason && row.kind !== 'reaction' && <p>处理原因 · {row.reason}</p>}
          {row.reply && (
            <p>
              {row.state === 'replied' || row.history?.some(h => h.event === 'phone_reply_verified') ? '已回复' : '拟回复'} · {row.reply}
            </p>
          )}
          <MessageReceipt ctx={ctx} onError={setError} row={row} saved={saved} />
          {!!row.history?.length && (
            <details>
              <summary>处理记录</summary>
              {row.history.map((h, i) => (
                <p key={i}>
                  {formatTimestamp(h.at)} ·{' '}
                  {
                    (
                      { site_attempt:'手动回复登记',site_conclude:'人工核对',preparation_stopped:'提交前结束准备，退回待审核',
                        phone_edited:'收到手机实际回复摘要',phone_reply_verified:'网页已核对相同回复',phone_preview:'手机回复预览', phone_assigned:'交给手机回复',phone_returned:'确认未发并交还网页',
                        phone_reply: '人工登记手机已回复', retry_requested: '重新执行', take: '人工接手', handle: '标记已处理', transfer: '转交主题', legacy: '旧记录', ignore: '忽略关注' } as Record<
                        string,
                        string
                      >
                    )[h.event]
                  }{' '}
                  {h.state} {h.text} {h.request?.to}
                </p>
              ))}
            </details>
          )}
        </>
      )}
    </article>
  )
}


interface ReceiptProps {
  ctx: PluginContext
  row: Message
  saved: () => void
  onError: (error: string) => void
}

function MessageReceipt({ ctx, row, saved, onError }: ReceiptProps) {
  if (row.read_only || !row.action_id) {return null}

  return <>
    <details>
      <summary>平台回执</summary>
      <pre className="whitespace-pre-wrap">{JSON.stringify(row.receipt, null, 2)}</pre>
    </details>
    {row.state === 'verify' && row.action && (
      <ActionManager ctx={ctx} onError={onError} refresh={async () => saved()} rows={[row.action]} />
    )}
  </>
}

function FollowerFacts({ row }: { row: Message }) {
  if (row.kind !== 'follow' || (row.platform && row.platform !== 'xiaohongshu')) {return null}

  return <div className="text-sm">
    <p>平台用户 {row.target || '未知'}</p>
    <p>{row.state === 'followed' || row.already_following ? '已回关' : row.follows_me ? '对方已关注本账号' : '旧记录缺少关系证据'}</p>
    {!row.read_only && <p>匹配条件 · {row.matching_terms?.join('、') || '无匹配项'}</p>}
  </div>
}


function AnswerField({row,busy,change}:{row:Message;busy:boolean;change:(action:string,text?:string)=>Promise<void>}) {
  const [text,setText]=useState(row.state==='review_pending'? row.proposal?.reply || '':'')

  return <section className="space-y-2">
    {row.proposal?.question && <p className="font-medium">{row.proposal.question}</p>}
    {row.proposal?.follow_up && <p>待跟进 · {row.proposal.follow_up}</p>}
    <textarea aria-label="补充已核实的答复" className="w-full rounded border bg-transparent p-2" disabled={busy} maxLength={500}
      onChange={e=>setText(e.target.value)} placeholder="填写已核实的回复，保存后仍需审核" value={text}/>
    <Button disabled={busy || !text.trim()} onClick={()=>void change('answer',text)} variant="outline">保存待审答复</Button>
    {row.state==='follow_up' && <Button disabled={busy} onClick={()=>void change('handle')} variant="ghost">已跟进，办结</Button>}
  </section>
}
