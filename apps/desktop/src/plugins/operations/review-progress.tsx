import { formatTimestamp } from '@hermes/plugin-sdk'

import type { Summary } from './content-library'

const labels = { approved: '审核通过', pending: '待审核', revise: '待修改', incomplete: '检查未完成' }
export type ReviewOutcome = keyof typeof labels
export type ReviewCounts = Record<ReviewOutcome, number>

const stages: Record<string, string> = {
  account: '账号确认',
  validation: '资料核对',
  cover: '封面',
  text: '正文',
  visual: '图片',
  combined: '正文和图片',
  approval: '审核'
}

interface Decision {
  stage?: string
  reason?: string
  visual_feedback?: { reason?: string }
  retry_pending?: boolean
  attempts?: number
}

export function ReviewFilter({
  counts,
  value,
  change
}: {
  counts: ReviewCounts
  value: string
  change: (value: string) => void
}) {
  return (
    <select
      aria-label="筛选审核结果"
      className="rounded border bg-background px-3 py-1.5 text-sm"
      onChange={e => change(e.target.value)}
      value={value}
    >
      <option value="all">全部审核结果 · {Object.values(counts).reduce((a, b) => a + b, 0)}</option>
      {Object.entries(counts).map(([key, n]) => (
        <option key={key} value={key}>
          {labels[key as ReviewOutcome]} · {n}
        </option>
      ))}
    </select>
  )
}

function parts(row: Summary, status: string) {
  const outcome = row.review_outcome

  if (!outcome || outcome === 'pending') {
    return null
  }

  const decision = row.automatic_review as Decision | undefined
  const stage = stages[decision?.stage || '']
  const scheduled = !!row.publication_state || (!!row.release && row.release.state !== 'cancelled')
  const progress = scheduled ? status.replace(/^已审核 · /, '') : '未排期'
  const title = (outcome !== 'approved' && stage ? stage + ' · ' : '') + labels[outcome]

  return { title, progress }
}

export function galleryProgress(row: Summary, status: string) {
  const result = parts(row, status)

  return result ? result.title + ' · ' + result.progress : status
}

export function ReviewProgress({ row, status, editable }: { row: Summary; status: string; editable: boolean }) {
  const result = parts(row, status)

  if (!result) {
    return !editable || status !== '待审核' ? (
      <span className="rounded bg-muted px-2 py-1 text-xs">{status}</span>
    ) : null
  }

  return (
    <div aria-label="审核和发布进度" className="flex flex-wrap items-center gap-2 text-xs">
      <span
        className={
          'rounded px-2 py-1 ' +
          (row.review_outcome === 'approved' ? 'bg-primary/10 text-primary' : 'bg-muted text-foreground')
        }
      >
        {result.title}
      </span>
      <span className="text-muted-foreground">{result.progress}</span>
    </div>
  )
}

export function VerificationProgress({ row }: { row: Summary }) {
  const tracking = row.tracking

  if (!tracking || !['submitted', 'unknown'].includes(row.publication_state || '')) {
    return null
  }

  if (tracking.state === 'needs_attention') {
    return <p className="text-xs text-muted-foreground">自动核对已停止，请先核对原发布记录，避免重复提交。</p>
  }

  if (tracking.state === 'active' && tracking.next_check_at) {
    return (
      <p className="text-xs text-muted-foreground">
        下次只读核对 {formatTimestamp(tracking.next_check_at)} · 不会重新提交
      </p>
    )
  }

  return null
}

export function ReviewDetail({ row }: { row: Summary }) {
  const review = row.automatic_review as Decision | undefined

  if (row.review_outcome === 'approved') {
    return null
  }

  if (row.review_outcome === 'incomplete') {
    return (
      <p className="text-sm text-muted-foreground">
        {review?.retry_pending ? '等待自动复检。' : ''}
        {review?.attempts && review.attempts > 1 ? '已检查 ' + review.attempts + ' 次。' : ''}
        {review?.visual_feedback?.reason || review?.reason || '尚未取得有效结论，请检查后复检。'}
      </p>
    )
  }

  if (row.cover_error) {
    return null
  }

  if (row.review_outcome === 'revise') {
    return (
      <p className="text-sm">
        {[row.quality_pass ? '' : row.quality_reason, review?.visual_feedback?.reason].filter(Boolean).join(' · ') ||
          review?.reason}
      </p>
    )
  }

  return row.quality_pass === false || row.quality_pass === 0 ? <p className="text-sm">{row.quality_reason}</p> : null
}
