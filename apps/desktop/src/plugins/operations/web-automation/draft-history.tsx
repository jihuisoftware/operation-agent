import { Button, formatTimestamp } from '@hermes/plugin-sdk'

import { type DraftObservation, observationText } from '../draft-observation'

import { checkedAccount, type Edit, type Library, type LibrarySession, manage } from './lesson-library'

interface Entry {
  started: string
  training: boolean
  transfer: 'filled' | 'uncertain'
  public_check: DraftObservation | null
}

interface Query {
  page: number
  uncertain_only: boolean
}

interface Results extends Query {
  pages: number
  total: number
  uncertain: number
  items: Entry[]
}

export interface HistoryRequest {
  history: Query
}

export interface DraftCatalog extends Library {
  receipts?: Results | null
}

export async function loadDraftCatalog(
  session: LibrarySession,
  supported: boolean,
  action: 'library' | Edit | HistoryRequest,
  current?: DraftCatalog
): Promise<DraftCatalog> {
  if (action === 'library' || 'row' in action) {
    const catalog = await manage('draft', session, action, current)

    return { ...catalog, receipts: supported ? null : undefined }
  }

  if (!current || !supported || current.receipts === undefined) {
    throw Error('请重新查看草稿规则。')
  }

  const { sample, principal } = await checkedAccount('draft', session, current)
  const { page, uncertain_only } = action.history

  const result = await session.api<Results>('/worker/draft-lesson', {
    ...session.binding,
    sample,
    principal,
    action: 'history',
    page,
    uncertain_only
  })

  await checkedAccount('draft', session, current)

  if (
    !Number.isSafeInteger(result.page) ||
    result.page < 1 ||
    result.page > result.pages ||
    result.uncertain_only !== uncertain_only ||
    !Array.isArray(result.items)
  ) {
    throw Error('填写记录已变化，请重新查看。')
  }

  // Reading history never renews an operator's pending confirmation.
  return { ...current, receipts: result }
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

  const read = (page: number, uncertain_only = false) => onRead({ history: { page, uncertain_only } })

  if (!rows) {
    return (
      <Button onClick={() => read(1)} size="sm" variant="outline">
        查看填写记录
      </Button>
    )
  }

  const { page, pages, uncertain_only: filtered } = rows

  return (
    <section aria-label="本站填写记录" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>
          共 {rows.total} 条，填写未确认 {rows.uncertain} 条
        </strong>
        <Button onClick={() => read(1, !filtered)} size="sm" variant="outline">
          {filtered ? '查看全部记录' : '只看填写未确认'}
        </Button>
        <Button onClick={() => read(page, filtered)} size="sm" variant="ghost">
          刷新填写记录
        </Button>
      </div>
      <p className="text-muted-foreground">
        仅列出本主题与当前站内账号能核对归属的记录。读回文字不能证明网站已保存或发布。请先核对草稿箱和公开作品，避免重复提交。
      </p>
      {!rows.items.length && <p role="status">{filtered ? '没有填写未确认的记录。' : '暂无可核对的填写记录。'}</p>}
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
          </li>
        ))}
      </ol>
      {pages > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={page <= 1} onClick={() => read(page - 1, filtered)} size="sm" variant="outline">
            上一页
          </Button>
          <span>
            第 {page} 页，共 {pages} 页
          </span>
          <Button disabled={page >= pages} onClick={() => read(page + 1, filtered)} size="sm" variant="outline">
            下一页
          </Button>
        </div>
      )}
    </section>
  )
}
