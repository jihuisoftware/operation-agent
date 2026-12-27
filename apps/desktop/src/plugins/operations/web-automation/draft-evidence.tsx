import { Button, ConfirmDialog, formatTimestamp } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type DraftObservation, observationMessage } from '../draft-observation'

import { checkedAccount, type Library, type LibrarySession } from './lesson-library'

type Choice = 'ack' | 'reopen'

interface Difference extends DraftObservation {
  started: string
  training: boolean
  number: number
  latest: DraftObservation['state']
  latest_at: string
  reviewed_at: string | null
  review: string
}

interface Query {
  page: number
  pending_only: boolean
}

export interface EvidencePage extends Query {
  total: number
  pending: number
  pages: number
  items: Difference[]
  issued: number
  recorded?: Choice
}

export interface EvidenceRequest {
  evidence: Query
  decision?: { choice: Choice; position: number; review: string }
}

const stale = '公开页差异已变化，请重新查看。'

function validEntry(row: Difference) {
  return row && Number.isSafeInteger(row.number) && row.number > 0 &&
    ['different', 'multiple', 'earlier', 'changed', 'unknown'].includes(row.state) &&
    Boolean(observationMessage(row.latest)) && typeof row.training === 'boolean' &&
    [row.started, row.observed_at, row.latest_at].every(value => Number.isFinite(Date.parse(value))) &&
    (row.reviewed_at === null || Number.isFinite(Date.parse(row.reviewed_at))) &&
    /^[a-f0-9]{64}$/.test(row.review)
}

function validate(result: EvidencePage, action: EvidenceRequest, issued: number) {
  if (result.issued !== issued || result.recorded !== action.decision?.choice ||
    result.pending_only !== action.evidence.pending_only ||
    ![result.total, result.pending, result.pages, result.page].every(value => Number.isSafeInteger(value) && value >= 0) ||
    result.pending > result.total || result.page < 1 || result.page > result.pages ||
    !Array.isArray(result.items) || result.items.length > 10 ||
    result.items.some(row => !validEntry(row) || (result.pending_only && row.reviewed_at))) {
    throw Error(stale)
  }
}

export async function readEvidence(
  session: LibrarySession, action: EvidenceRequest, catalog: Library, current: EvidencePage | null
) {
  const { decision } = action
  const { sample, principal } = await checkedAccount('draft', session, catalog)

  if (decision && current?.items[decision.position]?.review !== decision.review) {throw Error(stale)}

  try {
    const result = await session.api<EvidencePage>('/worker/draft-lesson', {
      ...session.binding, sample, principal, issued: catalog.issued,
      action: decision ? 'review_discrepancy' : 'discrepancies', ...action.evidence, ...decision
    })

    await checkedAccount('draft', session, catalog)
    validate(result, action, catalog.issued)

    return result
  } catch (error) {
    if (decision) {throw Error('公开页差异核对结果未确认。请重新查看，不要再次填写或发布。')}

    throw error
  }
}

interface Props {
  actor: string
  result?: EvidencePage | null
  run: (action: EvidenceRequest) => void
}

export function DraftEvidence({ actor, result, run }: Props) {
  const [position, setPosition] = useState<number>()
  const read = (page: number, pending_only: boolean) => run({ evidence: { page, pending_only } })

  if (result === undefined) {return null}

  if (!result) {
    return <Button onClick={() => read(1, true)} size="sm" variant="outline">查看公开页差异</Button>
  }

  const { page, pages, pending_only: pending } = result
  const selected = position !== undefined && result.items[position]

  const decision = selected && position !== undefined
    ? { position, choice: (selected.reviewed_at ? 'reopen' : 'ack') as Choice, review: selected.review }
    : undefined

  return (
    <section aria-label="本站公开页差异" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>公开页差异 {result.total} 条，待核对 {result.pending} 条</strong>
        <Button onClick={() => read(1, !pending)} size="sm" variant="outline">
          {pending ? '查看全部差异' : '只看待核对差异'}
        </Button>
        <Button onClick={() => read(page, pending)} size="sm" variant="ghost">刷新差异</Button>
      </div>
      <p className="text-muted-foreground">地址按每次填写单独编号。请回到网站核实原文、署名和时间。核对差异不会登记发布或解除防重。</p>
      {result.recorded && <p role="status">{result.recorded === 'ack' ? '已标记这条差异为已核对。' : '已恢复差异待核对。'}</p>}
      {!result.items.length && <p>{pending ? '没有待核对的公开页差异。' : '暂无公开页差异。'}</p>}
      <ol className="space-y-3">
        {result.items.map((row, index) => (
          <li className="space-y-1" key={row.review}>
            <strong>{row.training ? '训练稿' : '普通稿件'} · 填写于 {formatTimestamp(row.started)} · 地址 {row.number}</strong>
            <p>{formatTimestamp(row.observed_at)} · {observationMessage(row.state)}</p>
            {row.latest_at !== row.observed_at && (
              <p className="text-muted-foreground">最近观察 · {formatTimestamp(row.latest_at)} · {observationMessage(row.latest)}</p>
            )}
            {row.reviewed_at && <p>人工核对于 {formatTimestamp(row.reviewed_at)}</p>}
            <Button onClick={() => setPosition(index)} size="sm" variant="outline">
              {row.reviewed_at ? '撤销差异核对' : '标记差异已核对'}
            </Button>
          </li>
        ))}
      </ol>
      {pages > 1 && <div className="flex flex-wrap items-center gap-2">
        <Button disabled={page === 1} onClick={() => read(page - 1, pending)} size="sm" variant="outline">上一页差异</Button>
        第 {page} 页，共 {pages} 页
        <Button disabled={page >= pages} onClick={() => read(page + 1, pending)} size="sm" variant="outline">下一页差异</Button>
      </div>}
      {selected && decision && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel={selected.reviewed_at ? '确认撤销差异核对' : '确认已核对差异'}
          description={'账号 ' + actor + ' · 填写于 ' + formatTimestamp(selected.started) + ' · 地址 ' + selected.number +
            '。' + observationMessage(selected.state) + '只更新此条差异的本地核对状态，填写结论和发布记录保持不变。'}
          dismissOnConfirm
          onClose={() => setPosition(undefined)}
          onConfirm={() => run({ evidence: { page, pending_only: pending }, decision })}
          open
          title={selected.reviewed_at ? '将这条差异恢复为待核对？' : '已在网站核实这条差异？'}
        />
      )}
    </section>
  )
}
