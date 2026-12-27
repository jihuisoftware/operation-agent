import { Button, formatTimestamp } from '@hermes/plugin-sdk'

import { type DraftObservation, observationText } from '../draft-observation'

import { type EvidencePage, type EvidenceRequest, readEvidence } from './draft-evidence'
import { type Decision, DraftReview, type Review, validReview } from './draft-review'
import { checkedAccount, type Edit, type Library, type LibrarySession, manage } from './lesson-library'

interface Entry extends Review {
  training: boolean
  transfer: 'filled' | 'uncertain'
  public_check: DraftObservation | null
}

interface Query {
  page: number
  uncertain_only: boolean
  pending_only?: boolean
}

interface Results extends Query {
  pages: number
  total: number
  uncertain: number
  pending?: number
  issued?: number
  recorded?: Decision['choice']
  items: Entry[]
}

export interface HistoryRequest {
  history: Query
  decision?: Decision
}

export interface DraftCatalog extends Library {
  receipts?: Results | null
  evidence?: EvidencePage | null
}

function reviewMatches(current: DraftCatalog, result: Results, request: HistoryRequest, supported: boolean) {
  if (result.recorded !== request.decision?.choice) {return false}

  if (!supported) {return result.pending === undefined}

  return result.pending_only === (request.history.pending_only ?? false) && result.issued === current.issued &&
    result.pending !== undefined && Number.isSafeInteger(result.pending) && result.pending >= 0 &&
    result.pending <= result.uncertain && result.items.every(item =>
      validReview(item) && (!result.pending_only || (item.transfer === 'uncertain' && !item.resolution)))
}

interface CatalogSession extends LibrarySession {
  canReview: boolean
  canCheckEvidence: boolean
}

export async function loadDraftCatalog(
  session: CatalogSession,
  supported: boolean,
  action: 'library' | Edit | HistoryRequest | EvidenceRequest,
  current?: DraftCatalog
): Promise<DraftCatalog> {
  if (action === 'library' || 'row' in action) {
    const catalog = await manage('draft', session, action, current)

    return { ...catalog, receipts: supported ? null : undefined, evidence: session.canCheckEvidence ? null : undefined }
  }

  if ('evidence' in action) {
    if (!session.canCheckEvidence || !current || current.evidence === undefined) {
      throw Error('请重新管理草稿规则。')
    }

    const evidence = await readEvidence(session, action, current, current.evidence)

    return { ...current, receipts: supported ? null : undefined, evidence }
  }

  if (!current || !supported || current.receipts === undefined) {
    throw Error('请重新查看草稿规则。')
  }

  return readReceipts(session, action, current)
}

async function readReceipts(session: CatalogSession, action: HistoryRequest, current: DraftCatalog) {
  const { sample, principal } = await checkedAccount('draft', session, current)
  const { page, uncertain_only, pending_only = false } = action.history
  const { decision } = action

  if (decision && (!session.canReview || current.receipts?.items[decision.position]?.choices?.[decision.choice] !== decision.review)) {
    throw Error('填写记录已变化，请重新查看。')
  }

  try {
    const result = await session.api<Results>('/worker/draft-lesson', {
      ...session.binding, sample, principal, page, uncertain_only,
      action: decision ? 'review_fill' : 'history',
      ...(session.canReview && { pending_only, issued: current.issued }),
      ...decision
    })

    await checkedAccount('draft', session, current)

    if (
      !Number.isSafeInteger(result.page) || result.page < 1 || result.page > result.pages ||
      result.uncertain_only !== uncertain_only || !Array.isArray(result.items) ||
      !reviewMatches(current, result, action, session.canReview)
    ) {
      throw Error('填写记录已变化，请重新查看。')
    }

    return { ...current, receipts: result, evidence: session.canCheckEvidence ? null : undefined }
  } catch (error) {
    if (decision) {throw Error('人工核对结果未确认。请重新查看填写记录，不要重复填写。')}

    throw error
  }
}

interface Props {
  catalog: DraftCatalog
  onRead: (request: HistoryRequest) => void
}

export function DraftHistory({ catalog, onRead }: Props) {
  const rows = catalog.receipts

  if (rows === undefined) {
    return null
  }

  const read = (page: number, uncertain_only = false, pending_only = false) => onRead({ history: { page, uncertain_only, pending_only } })

  if (!rows) {
    return (
      <Button onClick={() => read(1)} size="sm" variant="outline">
        查看填写记录
      </Button>
    )
  }

  const { page, pages, uncertain_only: filtered, pending_only: pending } = rows
  const decide = (decision: Decision) => onRead({ history: { page, uncertain_only: filtered, pending_only: pending }, decision })

  return (
    <section aria-label="本站填写记录" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>
          共 {rows.total} 条，填写未确认 {rows.uncertain} 条{rows.pending !== undefined && '，待核对 ' + rows.pending + ' 条'}
        </strong>
        <Button onClick={() => read(1, !filtered)} size="sm" variant="outline">
          {filtered ? '查看全部记录' : '只看填写未确认'}
        </Button>
        {rows.pending !== undefined && (
          <Button onClick={() => read(1, false, !pending)} size="sm" variant="outline">
            {pending ? '查看全部记录' : '只看待核对'}
          </Button>
        )}
        <Button onClick={() => read(page, filtered, pending)} size="sm" variant="ghost">
          刷新填写记录
        </Button>
      </div>
      <p className="text-muted-foreground">
        仅列出本主题与当前站内账号能核对归属的记录。读回文字不能证明网站已保存或发布。请先核对草稿箱和公开作品，避免重复提交。
      </p>
      {rows.recorded && <p role="status">{rows.recorded === 'reopen' ? '已恢复待核对。' : '已登记人工核对，原填写状态和防重保留。'}</p>}
      {!rows.items.length && <p role="status">{pending ? '没有待核对的填写记录。' : filtered ? '没有填写未确认的记录。' : '暂无可核对的填写记录。'}</p>}
      <ol className="space-y-2">
        {rows.items.map((row, index) => (
          <li key={row.started + '-' + index}>
            <p>
              {formatTimestamp(row.started)} · {row.training ? '训练稿' : '普通稿件'} ·{' '}
              {row.transfer === 'filled' ? '已读回文字' : '填写未确认'}
            </p>
            {row.public_check && (
              <p className="text-muted-foreground">
                网页核对 · {formatTimestamp(row.public_check.observed_at)} · {observationText(row.public_check)}
              </p>
            )}
            {rows.pending !== undefined && row.transfer === 'uncertain' && (
              <DraftReview actor={catalog.actor} decide={decide} position={index} row={row} />
            )}
          </li>
        ))}
      </ol>
      {pages > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={page <= 1} onClick={() => read(page - 1, filtered, pending)} size="sm" variant="outline">
            上一页
          </Button>
          <span>
            第 {page} 页，共 {pages} 页
          </span>
          <Button disabled={page >= pages} onClick={() => read(page + 1, filtered, pending)} size="sm" variant="outline">
            下一页
          </Button>
        </div>
      )}
    </section>
  )
}
