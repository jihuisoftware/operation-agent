import { Button, Codicon, formatTimestamp, host, LogView, type PluginContext, PreviewImage, useValue } from '@hermes/plugin-sdk'
import { useEffect, useEffectEvent, useRef, useState } from 'react'

import { revisionBody } from './action-revision'
import { PUBLICATION_RETRY_MS } from './browser-timeouts'
import { PublicationSamples, readingMetrics, type WebMetrics } from './publication-samples'
import type { RecordRow } from './types'
import { LostPreparation, type LostWindow, WriteHistory, type WriteHistoryItem } from './write-history'

interface ImageComparison {
  asset_id: string
  evidence_id?: string
  position?: number
  method?: 'pixels' | 'visual'
  reference_only?: boolean
  similarity?: number
  pixels_equal?: boolean
  error?: string
  reason?: string
}

function comparisonLabel(item: ImageComparison) {
  const methods = { pixels: '解码像素一致', visual: '视觉核对通过' }
  const label = item.method && item.reference_only === false ? methods[item.method] : '仅作人工参考'
  const score = item.similarity === undefined ? item.error : `相似度 ${(item.similarity * 100).toFixed(2)}%`
  const pixels = item.pixels_equal === undefined || item.method === 'pixels' ? '' : `解码像素${item.pixels_equal ? '相同' : '不同'}`

  return [label, score, pixels, item.reason].filter(Boolean).join(' · ')
}

interface FinalSnapshot {
  id?: string
  account_id: string
  policy_version?: number
  created?: string
  content_hash?: string
  content: { title?: string; body?: string }
  assets: { id: string; name?: string; missing?: boolean }[]
  sources: { id: string; title?: string; url?: string }[]
}
interface LayoutHold {
  pending: boolean
  review: string | null
}

interface Detail {
  comment_hold?: LayoutHold | null
  publish_hold?: LayoutHold | null
  publish_pause?: string | null
  web_metrics?: WebMetrics | null
  write_attempts?: WriteHistoryItem[]
  lost_window?: LostWindow | null
  state?: string
  can_retry?: boolean
  can_check_comment?: boolean
  issue: { kind: string; title: string; help: string }
  tracking: { state?: string; next_check_at?: string; attempts?: number; checked_at?: string }
  snapshot: FinalSnapshot | null
  manual_history: { id: string; state: string; evidence: string; actor: string; at: string; previous_result: unknown }[]
}
interface Props { listOwnsRetry?: boolean; publicationQueueLabel?: string; ctx: PluginContext; row: RecordRow; refresh: () => Promise<unknown> }

export function ActionInspector(props: Props) {
  const owner = useValue(host.state.requestOwner)

  if (props.row.kind === 'dm') {return <p>请在私信页核对原会话。</p>}

  return <OwnedInspector {...props} key={`${owner.connectionId}:${owner.profile}:${props.row.id}`} owner={owner} />
}

function canRepublish(row: RecordRow, detail: Detail) {
  return row.kind === 'publish' && !detail.publish_hold && !detail.publish_pause &&
    (detail.can_retry || (detail.state ?? row.state) === 'confirmed_not_published')
}

function canRequestCheck(row: RecordRow, detail: Detail) {
  if (row.kind === 'comment') { return detail.can_check_comment === true }

  return ['unknown', 'submitted'].includes(String(row.state)) ||
    (row.kind === 'publish' && row.state === 'confirmed_not_published')
}

interface LayoutRecoveryProps {
  detail: Detail
  busy: boolean
  resume: (review: string, operation: string) => Promise<void>
}

function RecoveryControls({ detail, busy, resume, publication }: LayoutRecoveryProps & { publication: boolean }) {
  const lost = detail.lost_window

  return <>
    {lost && <LostPreparation busy={busy} key={lost.review} kind={publication ? 'publish' : 'comment'}
      lost={lost} stop={review => void resume(review, 'stop-preparation')} />}
    <LayoutRecovery busy={busy} detail={detail} resume={resume} />
  </>
}

function LayoutRecovery({ detail, busy, resume }: LayoutRecoveryProps) {
  const hold = detail.publish_hold ?? detail.comment_hold

  if (!hold) {return detail.publish_pause ? <p role="status">{detail.publish_pause}</p> : null}

  return <ReviewControl busy={busy} hold={hold} key={hold.review} publication={!!detail.publish_hold} resume={resume} />
}

interface ReviewControlProps extends Omit<LayoutRecoveryProps, 'detail'> {
  hold: LayoutHold
  publication: boolean
}

function ReviewControl({ hold, busy, publication, resume }: ReviewControlProps) {
  const [checked, setChecked] = useState(false)
  const token = hold.review
  const name = publication ? '图文发布' : '主动评论'
  const original = publication ? '原稿件' : '原评论'

  return (
    <div className="space-y-2 rounded border p-3 text-sm">
      <p className="font-medium">{name}已暂停</p>
      {hold.pending && <p>页面控件发生变化。请先核对{original}的结果，未确认前不能恢复。</p>}
      {!hold.pending && !token && <p>请切回正在运行的原业务后再核对。</p>}
      {token && (
        <>
          <p>如页面仍有异常，请保持暂停。恢复只影响后续任务，{original}不会重发。新任务仍需按计划取得单次许可。</p>
          <label className="flex items-center gap-2">
            <input checked={checked} disabled={busy} onChange={event => setChecked(event.target.checked)} type="checkbox" />
            {publication ? '已核对图文编辑页的发布控件和稿件预览' : '已核对原帖的评论输入框和发送控件'}，确认页面可用
          </label>
          <Button disabled={!checked || busy} onClick={() => {
            setChecked(false)
            void resume(token, publication ? 'resume-publishing' : 'resume-comments')
          }}>恢复后续{name}</Button>
        </>
      )}
    </div>
  )
}

function IssueSummary({ detail, queueLabel }: { detail: Detail; queueLabel?: string }) {
  if (queueLabel) { return <p className="font-medium" role="status">{queueLabel}</p> }

  return <>
      <div className="flex items-center gap-2" role="status"><Codicon name={detail.issue.kind === 'resolved' ? 'pass' : 'info'} /><strong>{detail.issue.title}</strong></div>
      <p className="text-sm text-muted-foreground">{detail.issue.help}</p>
      {detail.tracking.next_check_at && <p>{detail.tracking.state === 'checking' ? '正在只读核对' : detail.tracking.state === 'queued' ? '只读核对已排队' : `下次核对：${formatTimestamp(detail.tracking.next_check_at)}`} · 已核对 {detail.tracking.attempts || 0} 次</p>}
  </>
}

function OwnedInspector({ ctx, row, refresh, owner, listOwnsRetry, publicationQueueLabel }: Props & { owner: ReturnType<typeof host.state.requestOwner.get> }) {
  const [loadError, setLoadError] = useState('')
  const [detail, setDetail] = useState<Detail | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const observed = useRef('')
  const checking = ['queued', 'checking'].includes(detail?.tracking.state || '')
  const sampling = readingMetrics(detail?.web_metrics)
  const result = typeof row.result === 'string' ? JSON.parse(row.result) : row.result || {}

  const refreshOnCheck = useEffectEvent(async (next: Detail) => {
    const stamp = next.tracking.checked_at

    if (!stamp || stamp === observed.current) { return }
    observed.current = stamp

    if (stamp !== result.last_check?.at || next.state !== row.state) { await refresh() }
  })

  useEffect(() => {
    let active = true
    let loading = false

    const load = async () => {
      if (loading) { return }
      loading = true

      try {
        const next = await ctx.rest<Detail>(`/actions/${row.id}/detail`, { owner })

        if (active) {
          setDetail(next)
          setLoadError('')
          await refreshOnCheck(next)
        }
      } catch (reason) { if (active) { setLoadError(String(reason)) } }
      finally { loading = false }
    }

    void load()
    const timer = checking || sampling || ['submitted', 'unknown', 'executing', 'queued'].includes(String(row.state)) ? setInterval(() => void load(), 5000) : undefined

    return () => { active = false; clearInterval(timer) }
  }, [ctx, owner, row.id, row.state, row.result, revision, checking, sampling])

  const reviewAction = async (review?: string, operation = 'check') => {
    setBusy(true)
    setError('')

    try {
      if (review) {
        await ctx.rest(`/actions/${row.id}/${operation}`, { method: 'POST', owner, body: { review } })
      } else {
        await ctx.rest(`/actions/${row.id}/check`, { method: 'POST', owner })
      }

      setRevision(value => value + 1)
      await refresh()
    } catch (reason) {
      setError(String(reason))

      if (operation === 'stop-preparation') { setRevision(value => value + 1) }
    }
    finally { setBusy(false) }
  }

  const retry = async () => {
    setBusy(true)
    setError('')

    try {
      await ctx.rest(`/actions/${encodeURIComponent(row.id)}/retry`, {
        method: 'POST', body: revisionBody(row.action_revision), owner, timeoutMs: PUBLICATION_RETRY_MS
      })
    } catch (reason) { setError(String(reason)) }
    finally {
      setRevision(n => n + 1)

      try { await refresh() } finally { setBusy(false) }
    }
  }

  const diagnostic = async () => {
    setBusy(true)

    try {
      const file = await ctx.rest<{ name: string; data: string }>(`/actions/${row.id}/diagnostic`, { owner })
      downloadDiagnostic(file)
    } catch (reason) { setError(String(reason)) }
    finally { setBusy(false) }
  }


  return <div className="space-y-3">
    {(error || loadError) && <p role="alert">{error || loadError}</p>}
    {detail && <>
      <IssueSummary detail={detail} queueLabel={publicationQueueLabel} />
      <RecoveryControls busy={busy || !!loadError} detail={detail} publication={row.kind === 'publish'} resume={reviewAction} />
      {detail.web_metrics && <PublicationSamples ctx={ctx} identity={row.id} metrics={detail.web_metrics} owner={owner}
        reload={() => setRevision(value => value + 1)} />}
      <WriteHistory items={detail.write_attempts} />
      <div className="flex flex-wrap gap-2">
        {!publicationQueueLabel && canRequestCheck(row, detail) && <Button disabled={busy || checking} onClick={() => void reviewAction()}>立即核对（不重发）</Button>}
        {!listOwnsRetry && canRepublish(row, detail) && <Button disabled={busy} onClick={() => void retry()}>重新发布</Button>}
        {detail.issue.kind === 'login' && <Button onClick={() => host.navigate('/accounts')}>处理登录</Button>}
        <Button disabled={busy} onClick={() => void diagnostic()}>导出诊断包</Button>
      </div>
      {row.kind === 'publish' && detail.snapshot && <SnapshotView ctx={ctx} owner={owner} result={result} row={row} snapshot={detail.snapshot} />}
      {detail.manual_history.length > 0 && <details><summary>人工核对历史（{detail.manual_history.length}）</summary>{detail.manual_history.map(item => <div className="space-y-2 py-2" key={item.id}><p>{item.actor} · {formatTimestamp(item.at)} · {item.state}</p><p>{item.evidence}</p><details><summary>核对前原始回执</summary><LogView>{JSON.stringify(item.previous_result, null, 2)}</LogView></details></div>)}</details>}
    </>}
  </div>
}


function SnapshotView({ ctx, owner, row, snapshot, result }: { ctx: PluginContext; owner: ReturnType<typeof host.state.requestOwner.get>; row: RecordRow; snapshot: FinalSnapshot; result: Record<string, any> }) {
  const [showSnapshot, setShowSnapshot] = useState(false)
  const image = (assetId: string) => `/actions/${row.id}/snapshot/images/${assetId}`

  return <details onToggle={event => setShowSnapshot(event.currentTarget.open)}><summary className="cursor-pointer">最终稿与内容对比</summary>
        {showSnapshot && <div className="space-y-3 py-3">
          <p>账号：{snapshot.account_id} · 规则 v{snapshot.policy_version ?? '未知'}</p>
          {snapshot.created && <p>保存时间：{formatTimestamp(snapshot.created)}</p>}
          <h3 className="font-semibold">{snapshot.content.title}</h3>
          <p className="whitespace-pre-wrap">{snapshot.content.body}</p>
          <div className="grid grid-cols-2 gap-3">
            {snapshot.assets.map((asset, index) => <figure key={`${asset.id}:${index}`}><ProofImage ctx={ctx} owner={owner} path={image(asset.id)} /><figcaption>{index + 1}. {asset.name || '图片缺失'}{index === 0 && '（封面）'}</figcaption></figure>)}
          </div>
          {snapshot.sources.length > 0 && <details><summary>引用来源（{snapshot.sources.length}）</summary>{snapshot.sources.map(source => <p className="break-all" key={source.id}>{source.title || source.id} · {source.url}</p>)}</details>}
          {result.actual && <div><h3 className="font-semibold">平台实际内容</h3><p>{result.actual.title}</p><p className="whitespace-pre-wrap">{result.actual.body}</p></div>}
          {result.checks && <details><summary>逐项核对结果</summary><LogView>{JSON.stringify(result.checks, null, 2)}</LogView></details>}
          {result.checks?.images?.comparisons?.map((comparison: ImageComparison, index: number) => <div className="space-y-2" key={index}>
            <p>图片 {comparison.position ?? index + 1} · {comparisonLabel(comparison)}</p>
            <div className="grid grid-cols-2 gap-3"><figure><ProofImage ctx={ctx} owner={owner} path={image(comparison.asset_id)} /><figcaption>原图</figcaption></figure>{comparison.evidence_id && <figure><ProofImage ctx={ctx} owner={owner} path={`/browser-evidence/${encodeURIComponent(comparison.evidence_id)}`} /><figcaption>平台图参考缩略图</figcaption></figure>}</div>
          </div>)}
        </div>}
      </details>
}

function ProofImage({ ctx, owner, path }: { ctx: PluginContext; owner: ReturnType<typeof host.state.requestOwner.get>; path: string }) {
  const [src, setSrc] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    void ctx.rest<{ image?: string; data?: string; name?: string }>(path, { owner }).then(file => {
      if (active) { setSrc(file.image || `data:image/${file.name?.endsWith('.png') ? 'png' : file.name?.endsWith('.webp') ? 'webp' : 'jpeg'};base64,${file.data}`) }
    }).catch(reason => { if (active) { setError(String(reason)) } })

    return () => { active = false }
  }, [ctx, owner, path])

  return error ? <p role="alert">{error}</p> : src ? <PreviewImage alt="内容核对图片" className="max-h-80 max-w-full object-contain" src={src} /> : <Codicon name="loading" spinning />
}

export function downloadDiagnostic(file: { name: string; data: string }) {
  const bytes = Uint8Array.from(atob(file.data), c => c.charCodeAt(0))
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }))
  const link = document.createElement('a')
  link.href = url
  link.download = file.name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
