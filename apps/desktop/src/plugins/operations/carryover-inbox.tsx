import { Button, host } from '@hermes/plugin-sdk'

import type { DraftCounts } from './carryover-drafts'
import { carryoverPath } from './workspace-navigation'
import { type OperationScope, scopePath } from './workspace-state'

interface Counts {
  total: number
  manual: number
  approved: number
  oldest_day: string
}
export interface CarryoverSummary {
  day: string
  count: number
  publications: number
  interactions: number
  oldest_day: string | null
  inbox?: Counts
  drafts?: DraftCounts
}

interface Message {
  id: string
  cursor: number
  day: string
  platform: string
  source: 'reply' | 'follow'
  manual: boolean
  steps: ('reply' | 'like' | 'follow')[]
  checking: boolean
}
export interface Inbox extends Counts {
  items: Message[]
  next: number | null
}

const labels = { like: '点赞', reply: '回复', follow: '回关' }
const platforms: Record<string, string> = { xiaohongshu: '小红书', zhihu: '知乎' }

function validEntry(row: Message, day: string) {
  if (
    !row ||
    !Number.isSafeInteger(row.cursor) ||
    row.cursor < 1 ||
    typeof row.id !== 'string' ||
    !/^[a-f0-9]{64}$/.test(row.id) ||
    !/^\d{4}-\d{2}-\d{2}$/.test(row.day) ||
    row.day >= day ||
    !Array.isArray(row.steps) ||
    row.steps.length === 0 ||
    typeof row.checking !== 'boolean'
  ) {
    return false
  }

  if (row.manual === true) {
    return (
      /^manual-[a-f0-9]{32}$/.test(row.platform) &&
      row.source === 'reply' &&
      row.steps.length === 1 &&
      row.steps[0] === 'reply'
    )
  }

  if (row.manual !== false || !Object.hasOwn(platforms, row.platform)) {
    return false
  }

  if (row.source === 'follow') {
    return row.steps.length === 1 && row.steps[0] === 'follow'
  }

  return row.source === 'reply' && row.steps.every(value => value === 'like' || value === 'reply')
}

export function validInbox(inbox: Inbox | undefined, day: string) {
  if (inbox === undefined) {
    return true
  }

  return (
    !!inbox &&
    Array.isArray(inbox.items) &&
    inbox.items.every(row => validEntry(row, day)) &&
    Number.isSafeInteger(inbox.total) &&
    inbox.total >= inbox.items.length &&
    inbox.total === inbox.manual + inbox.approved &&
    (inbox.next === null || (Number.isSafeInteger(inbox.next) && inbox.next > 0))
  )
}

export function CarryoverLink({ summary, go }: { summary?: CarryoverSummary; go: (path: string) => void }) {
  if (!summary) {
    return null
  }

  const { inbox, drafts, oldest_day, day, count, publications, interactions } = summary
  const total = count + (inbox?.total ?? 0) + (drafts?.total ?? 0)

  if (!total) {
    return null
  }

  const oldest = [oldest_day, inbox?.oldest_day, drafts?.oldest_day].filter(Boolean).sort()[0]

  return (
    <div className="text-sm">
      <Button className="whitespace-normal text-left" onClick={() => go(carryoverPath(day))} size="sm" variant="link">
        跨日待核对 {total} 条 · 发布 {publications} · 互动 {interactions}
        {inbox && ' · 通知 ' + inbox.total}{drafts && ' · 网页草稿 ' + drafts.total}
        {!!drafts?.differences && '（含公开页差异 ' + drafts.differences + ' 条）'} · 最早 {oldest}
      </Button>
    </div>
  )
}

function Item({ row, scope }: { row: Message; scope: OperationScope }) {
  const params = new URLSearchParams({ tab: 'messages', platform: row.platform, source: row.source, record: row.id })
  const label = row.manual ? '网站回复' : platforms[row.platform] + (row.source === 'follow' ? '关注通知' : '评论通知')

  return (
    <li className="space-y-1">
      <strong>
        {label} · {row.day}
      </strong>
      <p className="text-sm">
        {row.manual
          ? '手动尝试已登记，等待人工结论'
          : (row.checking ? '正在只读核对' : '仍需核对') + ' · ' + row.steps.map(step => labels[step]).join('、')}
      </p>
      <Button onClick={() => host.navigate(scopePath('/interactions?' + params, scope))} size="sm" variant="outline">
        {row.manual ? '核对手动回复' : '查看原通知'}
      </Button>
    </li>
  )
}

interface Props {
  scope: OperationScope
  inbox?: Inbox
  cursor: number
  move: (cursor: number) => void
}

export function CarryoverInbox({ scope, inbox, cursor, move }: Props) {
  if (!inbox && !cursor) {
    return null
  }

  return (
    <section aria-label="跨日通知" className="space-y-3">
      <h3 className="font-semibold">通知待核对（{inbox?.total ?? 0}）</h3>
      <p className="text-sm text-muted-foreground">
        网站手动回复按登记日，已执行的通知按未决步骤的发起日归集。每条原消息只计一次。
      </p>
      {inbox?.items.length ? (
        <ol className="space-y-4">
          {inbox.items.map(row => (
            <Item key={row.id} row={row} scope={scope} />
          ))}
        </ol>
      ) : (
        <p role="status">本页已无待核对通知。</p>
      )}
      <div className="flex flex-wrap gap-2">
        {inbox?.next && (
          <Button onClick={() => move(inbox.next!)} size="sm" variant="outline">
            更早通知
          </Button>
        )}
        {cursor > 0 && (
          <Button onClick={() => move(0)} size="sm" variant="ghost">
            返回最新通知
          </Button>
        )}
      </div>
    </section>
  )
}
