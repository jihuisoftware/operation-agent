import { Button, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'

import { CarryoverDrafts, type DraftBacklog, validDrafts } from './carryover-drafts'
import { CarryoverInbox, type Inbox, validInbox } from './carryover-inbox'
import { type Timing, WaitTime } from './execution-quality'
import { $draftReviewChange } from './manual-site-session'
import { UNVERIFIED_HISTORY_PATH } from './workspace-navigation'
import { type OperationScope, scopeKey, scopePath } from './workspace-state'

interface Entry {
  id?: string
  cursor: number
  kind: string
  state: 'submitted' | 'unknown'
  day: string
  created: string
  timing?: Timing | null
}

interface Page {
  inbox?: Inbox
  drafts?: DraftBacklog
  scope: OperationScope
  day: string
  total: number
  items: Entry[]
  next: number | null
}

const names: Record<string, string> = {
  publish: '图文发布',
  comment: '主动评论',
  reply: '评论回复',
  dm: '私信',
  follow: '回关',
  like: '点赞'
}

function Original({ row, scope }: { row: Entry; scope: OperationScope }) {
  const direct = row.kind === 'dm'
  const path = direct ? '/interactions?tab=direct' : UNVERIFIED_HISTORY_PATH + '&record=' + encodeURIComponent(row.id!)

  return (
    <li className="space-y-1">
      <strong>
        {Object.hasOwn(names, row.kind) ? names[row.kind] : '互动'} · {row.day} ·{' '}
        {row.state === 'submitted' ? '已提交' : '结果未知'}
      </strong>
      <p className="text-sm">动作创建 · {formatTimestamp(row.created)}</p>
      <WaitTime timing={row.timing} />
      <Button onClick={() => host.navigate(scopePath(path, scope))} size="sm" variant="outline">
        {direct ? '前往私信核对' : '核对原动作'}
      </Button>
    </li>
  )
}

export function Carryover({ ctx, day }: { ctx: PluginContext; day: string }) {
  const [params] = useSearchParams()
  const business = params.get('business_id')
  const topic = params.get('topic_id')
  const [cursor, setCursor] = useState(0)
  const [inboxCursor,setInboxCursor]=useState(0)
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState('')

  useEffect(() => {
    if (!business || !topic) {return}

    const scope = { business_id: business, topic_id: topic }

    return $draftReviewChange.listen(event => {
      if (event?.key === scopeKey(host.state.requestOwner.get(), scope)) {setRevision(value => value + 1)}
    })
  }, [business, topic])

  useEffect(() => {
    let active = true
    setError('')
    setPage(undefined)
    const query = new URLSearchParams({ before: String(cursor), day })

    if(inboxCursor){query.set('inbox_before',String(inboxCursor))}
    void ctx
      .rest<Page>('/attention/carryover?' + query)
      .then(result => {
        if (!active) {
          return
        }

        if (
          result.day !== day ||
          !business || result.scope?.business_id !== business ||
          !topic || result.scope?.topic_id !== topic ||
          !Array.isArray(result.items) || !validInbox(result.inbox,day) || !validDrafts(result.drafts, day) ||
          result.items.some(row => row.kind !== 'dm' && !row.id)
        ) {
          throw Error('跨日清单不可用，请刷新或更新后台。')
        }

        setPage(result)
      })
      .catch(reason => {
        if (active) {
          setError(String(reason))
        }
      })

    return () => {
      active = false
    }
  }, [ctx, cursor, inboxCursor, day, revision, business, topic])

  return (
    <section aria-label="跨日待核对" className="space-y-3 p-4">
      <header className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto font-semibold">跨日待核对{page && '（' + (page.total + (page.inbox?.total ?? 0) + (page.drafts?.total ?? 0)) + '）'}</h2>
        <Button onClick={() => setRevision(value => value + 1)} size="sm" variant="ghost">
          刷新
        </Button>
      </header>
      <p className="text-muted-foreground">
        按当前主题时区，列出 {day} 之前发起、结果仍待核对的发布、互动、通知及网页草稿。请先查看原回执，避免重复提交。
      </p>
      {error && <p role="alert">{error}</p>}
      {!page && !error && <p role="status">正在加载…</p>}
      {page && (
        <>
          {page.drafts && <CarryoverDrafts drafts={page.drafts} scope={page.scope} />}
          <CarryoverInbox cursor={inboxCursor} inbox={page.inbox} move={setInboxCursor} scope={page.scope}/>
          {(page.inbox || page.drafts) && page.total > 0 && <h3 className="font-semibold">其他动作（{page.total}）</h3>}
          <ol className="space-y-4">
            {page.items.map(row => (
              <Original key={row.cursor} row={row} scope={page.scope} />
            ))}
          </ol>
          {!page.items.length && ((!page.inbox && !page.drafts) || page.total > 0) && (
            <p role="status">{page.total ? '本页已无待核对记录。' : '此前运营日没有待核对的动作。'}</p>
          )}
          {page.next !== null && (
            <Button onClick={() => setCursor(page.next!)} size="sm" variant="outline">
              更早记录
            </Button>
          )}
        </>
      )}
      {cursor > 0 && (
        <Button onClick={() => setCursor(0)} size="sm" variant="ghost">
          返回最新
        </Button>
      )}
    </section>
  )
}
