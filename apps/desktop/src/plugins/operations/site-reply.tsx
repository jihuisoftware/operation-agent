import {
  Button,
  ConfirmDialog,
  CopyButton,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  type PluginContext
} from '@hermes/plugin-sdk'
import { type ReactNode, useEffect, useRef, useState } from 'react'

import type { CommentReference } from './comment-inbox'
import { CommentOriginLink } from './comment-origin-link'
import { sensitiveLessonText } from './lesson-privacy'
import { type AnswerOffer, type AnswerOperation, LocalReplies, RememberAnswer } from './site-answers'
import { SendSiteReply } from './site-delivery-panel'
import type {SiteObservation} from './site-observation'
import { CheckAttempt, type CheckOperation, ReportAttempt } from './site-reply-checks'
import { SiteReplyReceipt } from './site-reply-receipt'

interface SharedReplyQuota {
  day: string
  used: number
  limit: number
}

export interface SiteReplyOffer {
  observation?:SiteObservation|null
  origin?: CommentReference
  answer?: AnswerOffer
  state: 'available' | 'pending' | 'suggested' | 'question' | 'reviewed' | 'unavailable' | 'checking'
  reported_at?:string
  can_send?: boolean
  approval_receipt?: string
  send_blocked?: string
  shared_reply_quota?: SharedReplyQuota
  previous_reply?: { reference: string; proof: string }
  can_report?:boolean
  review?: string
  text?: string
  reason?: string
}

const suggestLabel: Partial<Record<SiteReplyOffer['state'], string>> = {
  available: '请助手拟回复',
  question: '补充事实再拟稿'
}

interface Props {
  site: string
  destination?: string
  ctx: PluginContext
  busy: boolean
  id: string
  revision: string
  comment: string
  offer: SiteReplyOffer
  refresh: () => void
  manual: boolean
}

interface ConsentProps {
  comment: string
  question?: string
  cancel: () => void
  submit: (fact: string) => void
}

function Consent({ comment, question, cancel, submit }: ConsentProps) {
  const [fact, setFact] = useState('')
  const invalid = sensitiveLessonText(fact, 'keyword')

  return (
    <Dialog
      onOpenChange={open => {
        if (!open) {
          cancel()
        }
      }}
      open
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>请助手为这条评论拟稿？</DialogTitle>
          <DialogDescription>
            仅将下方评论和补充事实发给当前文本模型，可能产生费用。助手不能访问网站或发送回复。
          </DialogDescription>
        </DialogHeader>
        <blockquote className="max-h-40 overflow-auto break-words whitespace-pre-wrap">{comment}</blockquote>
        {question && <p>待核实 · {question}</p>}
        <label className="grid gap-1">
          <span>可公开的补充事实{question ? '' : '（选填）'}</span>
          <textarea
            aria-label="可公开的补充事实"
            className="rounded border bg-background p-2"
            maxLength={300}
            onChange={e => setFact(e.target.value)}
            placeholder="只填写已核实的事实，不要提供个人信息"
            rows={3}
            value={fact}
          />
        </label>
        {invalid && <p role="alert">补充信息可能包含敏感内容，请移除后再拟稿。</p>}
        <DialogFooter>
          <Button onClick={cancel} variant="ghost">
            取消
          </Button>
          <Button disabled={invalid || Boolean(question && !fact.trim())} onClick={() => submit(fact.trim())}>
            确认仅拟稿
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

interface EditorProps {
  link: ReactNode
  offer: SiteReplyOffer
  comment:string
  destination?: string
  save:(action:AnswerOperation|CheckOperation|'site_send',fields:Record<string,unknown>)=>Promise<void>
  busy: boolean
  review: (text: string) => void
  copy: () => Promise<string>
  onCopyError: () => void
}

function ReplyApproval({ offer, busy, comment, save, destination }:
  Pick<EditorProps, 'offer' | 'busy' | 'comment' | 'save' | 'destination'>) {
  if (offer.previous_reply) {return null}

  if (offer.send_blocked) {
    return <p className="text-sm text-muted-foreground" role="status">
      {offer.send_blocked}。请重新打开原通知，核对本人是否已经回复。
    </p>
  }

  const quota = offer.shared_reply_quota
  const full = quota && quota.used >= quota.limit

  return (
    <>
      {quota && <p className="text-sm text-muted-foreground" role="status">
        账号共享回复额度 · {quota.day} · 已用 {quota.used} / {quota.limit} 条。
        {full ? '暂无可用额度，请核对计划或次日再打开原评论。' : '批准时会再次核对共享额度和主题限额。'}
      </p>}
      {!full && offer.can_send && destination && offer.text && (
        <SendSiteReply busy={busy} comment={comment} destination={destination}
          reply={offer.text} submit={() => void save('site_send', { confirmed: true })} />
      )}
    </>
  )
}

function Editor({ link, offer, busy, review, copy, onCopyError, comment, save, destination }: EditorProps) {
  const [text, setText] = useState(offer.text || '')
  const reviewed = offer.state === 'reviewed' && text === offer.text
  const invalid = sensitiveLessonText(text, 'keyword')
  const attempt = useRef<AbortController | null>(null)
  useEffect(() => () => attempt.current?.abort(), [])

  async function verifiedCopy() {
    attempt.current?.abort()
    const request = new AbortController()
    attempt.current = request
    const result = await copy()

    return request.signal.aborted ? '' : result
  }

  return (
    <>
      <label className="grid gap-1">
        <span>{reviewed ? '已复核的回复草稿' : '回复草稿 · 请核对事实后保存'}</span>
        <textarea
          aria-label="回复草稿"
          className="rounded border bg-background p-2"
          disabled={busy}
          maxLength={500}
          onChange={event => {
            attempt.current?.abort()
            setText(event.target.value)
          }}
          rows={3}
          value={text}
        />
      </label>
      <p className="text-sm text-muted-foreground">保存或复制都不会发送。请先核对原评论和回复。</p>
      {text === offer.text && link}
      {invalid && <p role="alert">草稿可能包含敏感内容，请先移除。</p>}
      {reviewed ? (
        <CopyButton disabled={busy} label="复制已复核回复" onCopyError={onCopyError} text={verifiedCopy}>
          复制已复核回复
        </CopyButton>
      ) : (
        <Button disabled={busy || !text.trim() || invalid} onClick={() => review(text.trim())} size="sm">
          复核并保存
        </Button>
      )}
      {reviewed && <ReplyApproval busy={busy} comment={comment} destination={destination} offer={offer} save={save} />}
      {reviewed && offer.answer && <RememberAnswer answer={offer.answer} busy={busy} comment={comment} key={offer.answer.review} save={save} text={text}/>}
      {reviewed && offer.can_report && <ReportAttempt busy={busy} comment={comment} submit={save} text={text}/>}
    </>
  )
}

function useActions({ ctx, id, revision, offer, busy, refresh }: Props) {
  const [approval, setApproval] = useState<{ receipt: string; acknowledged: boolean }>()
  const [error, setError] = useState('')
  const [reloadLabel, setReloadLabel] = useState('重新查看拟稿')
  const [saving, setSaving] = useState(false)
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [ctx, revision, id])
  const path = '/messages/' + encodeURIComponent(id)
  const { review } = offer

  async function save(
    operation: 'site_send' | 'site_recover' | 'site_review' | 'site_suggest' | 'site_discard' | AnswerOperation | CheckOperation,
    fields: Record<string, unknown> = {}
  ) {
    if (busy || pending.current) {
      return
    }

    const request = new AbortController()
    const receipt = operation === 'site_send' ? offer.approval_receipt : undefined
    pending.current = request
    setSaving(true)

    try {
      await ctx.rest(path, {
        method: 'POST',
        body: { operation, revision, review, ...fields },
        ...(operation === 'site_suggest' ? { timeoutMs: 400000 } : {})
      })

      if (!request.signal.aborted) {
        if (receipt) {setApproval({ receipt, acknowledged: true })}
        refresh()
      }
    } catch {
      if (!request.signal.aborted) {
        if (receipt) {
          setApproval({ receipt, acknowledged: false })

          return
        }

        const check = ['site_send', 'site_attempt', 'site_conclude', 'site_recover'].includes(operation)
        setReloadLabel(check?'重新读取核对进度':'重新查看拟稿')
        setError(check?'登记结果未确认，请重新查看核对进度，勿重复提交。':'拟稿结果未确认，请重新查看原消息。不会自动重试。')
      }
    } finally {
      pending.current = null

      if (!request.signal.aborted) {
        setSaving(false)
      }
    }
  }

  async function copy() {
    const result = await ctx.rest<{ text: string }>(path, {
      method: 'POST',
      body: { operation: 'site_copy', revision, review }
    })

    if (result.text !== offer.text) {
      throw Error('草稿已变化')
    }

    return result.text
  }

  return { error, setError, saving, save, copy, reloadLabel, approval }
}

function PreviousReply({ offer, busy, actions }: Pick<Props, 'offer' | 'busy'> & { actions: ReturnType<typeof useActions> }) {
  const previous = offer.previous_reply

  if (!previous) {return null}

  return (
    <section aria-label="原回复核对" className="space-y-2 rounded-md border p-3 text-sm">
      <p>重新添加网站前，这条评论有一条结果未确认的回复。请勿重复发送。</p>
      <p className="text-muted-foreground">回复核对编号 {previous.reference} · 将比对当时批准的原文，不使用当前草稿，也不占用回复额度。</p>
      <Button disabled={busy || actions.saving}
        onClick={() => void actions.save('site_recover', { proof: previous.proof })} size="sm" variant="outline">
        只读核对原回复
      </Button>
    </section>
  )
}

function ReplyBody({offer,comment,busy,id,site,actions,destination}: Props & {actions:ReturnType<typeof useActions>}){
  const {saving,save,copy,setError}=actions
  const disabled=busy||saving
  const link=offer.origin && <CommentOriginLink busy={disabled} site={site} target={{...offer.origin,message:id}}/>

  if(offer.state==='checking'){
    return <CheckAttempt at={offer.reported_at} busy={disabled} comment={comment} link={link} observation={offer.observation} submit={save} text={offer.text||''}/>
  }

  if (!['suggested','reviewed'].includes(offer.state)){return link??null}

  return (
    <Editor
      busy={disabled}
      comment={comment}
      copy={copy}
      destination={destination}
      link={link}
      offer={offer}
      onCopyError={() => setError('复制未确认，请重新查看拟稿并核对剪贴板。')}
      review={text => void save('site_review', { text })}
      save={save}
    />
  )
}

export function SiteReply(props: Props) {
  const { comment, offer, busy, refresh, manual } = props
  const [modal, setModal] = useState<'request' | 'discard'>()
  const actions=useActions(props)
  const { error, setError, saving, save } = actions
  const { state, review } = offer

  if (actions.approval) {
    return <SiteReplyReceipt {...actions.approval} ctx={props.ctx} id={props.id} refresh={refresh} />
  }

  if (state === 'unavailable') {
    return <p className="text-sm text-muted-foreground">暂不能拟稿 · {offer.reason}</p>
  }

  if (state === 'pending' || error) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        {error ? <p role="alert">{error}</p> : <p role="status">助手正在拟稿，尚未发送回复。</p>}
        <Button
          disabled={busy}
          onClick={() => {
            setError('')
            refresh()
          }}
          size="sm"
          variant="outline"
        >
          {actions.reloadLabel}
        </Button>
      </div>
    )
  }

  if (!review) {
    return null
  }

  if(state==='checking'){return <ReplyBody {...props} actions={actions}/>}

  return (
    <section aria-label="网站评论回复草稿" className="space-y-2">
      <PreviousReply actions={actions} busy={busy} offer={offer} />
      {state === 'question' && <p>回复前请核实 · {offer.text}</p>}
      {offer.reason && <p className="text-sm text-muted-foreground">暂不能拟稿 · {offer.reason}</p>}
      <ReplyBody {...props} actions={actions} />
      <div className="flex flex-wrap items-center gap-2">
        {saving ? (
          <span role="status">正在处理回复草稿…</span>
        ) : (
          <>
            {offer.answer && suggestLabel[state] && <LocalReplies answer={offer.answer} busy={busy} comment={comment} key={offer.answer.review} save={save}/>}
            {manual && !offer.reason && suggestLabel[state] && (
              <Button disabled={busy} onClick={() => setModal('request')} size="sm" variant="outline">
                {suggestLabel[state]}
              </Button>
            )}
            {state !== 'available' && (
              <Button disabled={busy} onClick={() => setModal('discard')} size="sm" variant="ghost">
                放弃草稿
              </Button>
            )}
          </>
        )}
      </div>
      {modal === 'request' && (
        <Consent
          cancel={() => setModal(undefined)}
          comment={comment}
          question={state === 'question' ? offer.text : undefined}
          submit={fact => {
            setModal(undefined)
            void save('site_suggest', { confirmed: true, fact })
          }}
        />
      )}
      {modal === 'discard' && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel="确认放弃"
          description="将删除本地草稿，保留原评论和处理进度。"
          onClose={() => setModal(undefined)}
          onConfirm={() => save('site_discard')}
          open
          title="放弃这份回复草稿？"
        />
      )}
    </section>
  )
}
