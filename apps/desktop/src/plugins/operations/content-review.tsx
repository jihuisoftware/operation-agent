import { Button, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { CoverGrid } from './cover-grid'
import { DraftCosts } from './draft-costs'
import { reviewError, type VerificationHold } from './publication-conflict'
import { type PublicationWait, PublicationWaiting } from './publication-waiting'
import { ContentReviewDecision } from './review-policy'
import { Reschedule } from './schedule-actions'
import { SourceRefresh } from './source-refresh'
import type { RecordRow } from './types'

interface Props {
  ctx: PluginContext
  row: RecordRow
  refresh: () => Promise<unknown>
}

interface Feedback {
  version: string
  items: { line: number; reason: string }[]
}

function PhoneMarks({ row }: { row: RecordRow }) {
  const feedback = row.phone_feedback as Feedback | undefined

  if (!feedback) {return null}
  const lines = typeof row.body === 'string' ? row.body.split('\n') : []

  return <section aria-label="手机修改建议" className="space-y-1 text-left text-sm">
    <p className="font-medium">手机修改建议 · {feedback.items.length} 条</p>
    {feedback.items.map(({ line, reason }, index) => <div key={index}>
      <p>{line ? '正文第 ' + line + ' 行' : '标题'} · {reason}</p>
      {line > 0 && lines[line - 1] && <p className="break-words text-muted-foreground">{lines[line - 1]}</p>}
    </div>)}
  </section>
}

export function ApproveContent({ctx, row, refresh, onHold}: Props & { onHold?: (value: VerificationHold) => void }) {
  const held = (row.release as VerificationHold | undefined)?.state === 'awaiting_verification'
  const feedback = row.phone_feedback as Feedback | undefined
  const [readVersion, setReadVersion] = useState<string>()
  const acknowledged = !feedback || readVersion === feedback.version
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const approve = async () => {
    setBusy(true)
    setNotice('')
    setError('')

    try {
      const release = row.release as {revision?: number} | undefined

      const result = await ctx.rest<VerificationHold | {state: string}>(`/content/${encodeURIComponent(row.id)}/approve`, {method:'POST', body:{
        expected_revision: release?.revision ?? 0, version: row.policy_version, content_revision: row.content_revision,
        ...(feedback ? { feedback_version: readVersion } : {}),
        ...(row.source_signatures ? { confirmed_sources: row.source_signatures } : {}),
        ...(row.asset_consent ? { confirmed_assets: row.asset_consent } : {})
      }})

      if (result?.state === 'awaiting_verification' && 'conflict' in result) {
        if (held) { setNotice('仍有同文发布记录，未安排发布。') }
        else { onHold?.(result) }
      }

      await refresh()
    } catch (reason) { setError(reviewError(reason)) }
    finally { setBusy(false) }
  }

  return <div className="space-y-1 text-right">
    {feedback && <>
      <PhoneMarks row={row} />
      <label className="flex items-center gap-2 text-sm">
        <input checked={acknowledged} disabled={busy}
          onChange={event => setReadVersion(event.target.checked ? feedback.version : undefined)} type="checkbox" />
        已核对本版手机修改建议
      </label>
    </>}
    <Button disabled={busy || !acknowledged || !!row.material_problem || !row.content_revision || !(row.asset_ids as string[] | undefined)?.length}
      onClick={() => void approve()} size="sm">{busy ? '正在检查…' : held ? '重新检查并排期' : '审核通过'}</Button>
    {notice && <p className="text-sm" role="status">{notice}</p>}
    {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
  </div>
}

interface ReviewProps extends Props {
  showApprove?: boolean
}

function ReleasePlan({ctx, row, refresh, showApprove}:ReviewProps) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const release = row.release as { reviewer?: string; state: string; publish_at: string; revision: number; detail?: string; waiting?: PublicationWait } | null

  const cancelSchedule = async () => {
    setPending(true)
    setError('')

    try {
      await ctx.rest(`/content/${row.id}/cancel-schedule`, { method: 'POST', body: {
        expected_revision: release?.revision || 0
      } })
      await refresh()
    } catch (reason) { setError(String(reason)) } finally { setPending(false) }
  }

  return <>
    {release && ['scheduled','waiting_slot'].includes(release.state)
      ? <>{row.material_problem ? <p>请取消旧排期，核对资料后重新审核。</p> : <p>{release.reviewer === 'automatic' ? '自动审核通过' : '人工审核通过'} · {release.publish_at ? formatTimestamp(release.publish_at) : '等待账号自动排期'}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button disabled={pending} onClick={() => void cancelSchedule()} variant="outline">取消排期</Button>
            {!row.material_problem && <Reschedule ctx={ctx} refresh={refresh} row={row} />}
          </div></>
      : release?.state === 'awaiting_verification'
        ? <Button disabled={pending} onClick={() => void cancelSchedule()} variant="outline">撤销审核</Button>
      : showApprove && <ApproveContent ctx={ctx} refresh={refresh} row={row} />}
    {!row.material_problem && <PublicationWaiting waiting={release?.waiting} />}
    {release?.state !== 'awaiting_verification' && release?.detail && <p>{release.detail}</p>}
    {release?.state === 'scheduled' && <p className="text-sm">保存封面修改会更新原内容并取消当前排期，重新审核后由账号自动排期。</p>}
    {error && <p role="alert">{error}</p>}
  </>
}

export function ContentReview({ ctx, row, refresh, showApprove = true }: ReviewProps) {
  const visual = row.visual_check as { reason?: string; issues?: string[]; suggestions?: string[] } | undefined

  if (row.publication_state) { return null }

  return <section aria-label="审核与排期" className="space-y-3">
    {Array.isArray(row.asset_ids) && row.asset_ids.length>0 && <CoverGrid ctx={ctx} id={row.id} key={JSON.stringify([row.id,row.asset_ids,row.target_account])}/>}
    {Array.isArray(row.overlap_notes) && row.overlap_notes.map((note,i)=><p key={i}>与已发稿《{note.title}》部分相近，建议换一个案例或补充新信息。「{note.quote}」</p>)}
    {visual && <details><summary>查看图片评审详情</summary><p>{visual.reason}</p>
      {visual.issues?.length ? <strong>必须修复</strong> : null}
      {visual.issues?.map((issue, index) => <p key={index}>{String(issue)}</p>)}
      {visual.suggestions?.length ? <strong>可选优化</strong> : null}
      {visual.suggestions?.map((note, index) => <p key={index}>{String(note)}</p>)}</details>}
    <DraftCosts ctx={ctx} id={row.id} key={row.id}/>
    <ContentReviewDecision ctx={ctx} refresh={refresh} row={row} />
    {typeof row.refreshed_sources === 'number' && (!row.release || (row.release as {state:string}).state === 'cancelled') &&
      <p role="status">已更新 {row.refreshed_sources} 条来源引用。请核对正文和配图后再人工审核。</p>}
    {typeof row.material_problem === 'string' && <p className="text-sm text-destructive" role="alert">{row.material_problem}</p>}
    {row.source_refresh === true && <SourceRefresh ctx={ctx}
      key={JSON.stringify([row.id, row.content_revision, row.policy_version, (row.release as {revision?:number} | null)?.revision])}
      refresh={refresh} row={row} />}
    {!showApprove && <PhoneMarks row={row} />}
    <ReleasePlan ctx={ctx} refresh={refresh} row={row} showApprove={showApprove} />
    {row.visual_error && row.cover_origin === 'generated_typography' ? (
      <p className="text-sm">当前使用本地文字封面。杂志组图尚未完成：{String(row.visual_error)}</p>
    ) : null}
  </section>
}

export function GenerateContent({ ctx, refresh }: Pick<Props, 'ctx' | 'refresh'>) {
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState('')

  const generate = async () => {
    setPending(true)
    setNotice('正在生成完整图文，完成后按当前审核策略处理')

    try {
      const { version } = await ctx.rest<{ version: number }>('/policy')

      const result = await ctx.rest<{ detail: string }>('/content/generate', { method: 'POST', timeoutMs: 1_800_000,
        body: { version, request_id: crypto.randomUUID() } })

      setNotice(result.detail)
      await refresh()
    } catch (reason) { setNotice(String(reason)) } finally { setPending(false) }
  }

  return <div className="space-y-2"><Button disabled={pending} onClick={() => void generate()}>生成图文</Button>
    {notice && <p role="status">{notice}</p>}</div>
}
