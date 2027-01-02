import { Button, formatTimestamp } from '@hermes/plugin-sdk'

export interface Release {
  site?: string
  content_id: string
  reconcile_at?: string
  id: string
  revision: number
  title: string
  name: string
  account_id: string
  state: string
  timeout?: 'pickup' | 'send' | 'check'
  at: string
  checked_at?: string
  next_check?: string
  counts?: Record<string, number>
  url?: string
  detail: string
}

const states: Record<string, string> = {
  scheduled: '已排期',
  queued: '待领取',
  running: '正在发布',
  checking: '正在核对',
  unknown: '待核对',
  published: '已核实发布',
  blocked: '未完成',
  cancelled: '已取消'
}

const metrics: Record<string, string> = {
  views: '浏览',
  likes: '点赞',
  comments: '评论',
  favorites: '收藏',
  shares: '分享'
}

interface Props {
  matched?: string[]
  items: Release[]
  busy: boolean
  readOnly?: boolean
  submit: (row: Release, action: string) => void
}

export function Releases({ items, busy, readOnly, submit, matched }: Props) {
  return (
    <section aria-label="分发记录" className="space-y-3">
      {items.map(row => {
        const act = (action: string) => submit(row, action)
        const unclaimed = row.state === 'blocked' && row.timeout === 'pickup'

        return (
          <div className="space-y-1 border-b pb-2" key={row.id}>
            <h3 className="break-words text-sm font-medium">{row.title}</h3>
            <div className="flex flex-wrap items-center gap-2">
              <span className="break-all text-sm text-muted-foreground">
                {row.name} · {row.account_id}
              </span>
              <span className="text-sm">{states[row.state]}</span>
              {matched?.includes(row.id) && <span className="text-xs font-medium text-primary">本次批准</span>}
              {!readOnly && (unclaimed || ['scheduled', 'queued', 'running'].includes(row.state)) && (
                <Button disabled={busy} onClick={() => act('cancel')} size="sm" variant="outline">
                  {unclaimed ? '结束未领取任务' : '取消分发'}
                </Button>
              )}
              {!readOnly && ['unknown', 'published'].includes(row.state) && (
                <Button disabled={busy} onClick={() => act('check')} size="sm" variant="outline">
                  {row.state === 'published' ? '更新公开数据' : '只读核对作品'}
                </Button>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              {formatTimestamp(row.at)} · {row.detail}
            </p>
            {row.reconcile_at && (
              <p className="text-xs">
                只读核对 · {formatTimestamp(row.reconcile_at)}
                {!readOnly && (
                  <Button disabled={busy} onClick={() => act('stop_recheck')} size="sm" variant="link">
                    停止自动核对
                  </Button>
                )}
              </p>
            )}
            {row.next_check && (
              <p className="text-xs">
                定时采样 · {formatTimestamp(row.next_check)}
                {!readOnly && (
                  <Button disabled={busy} onClick={() => act('stop_tracking')} size="sm" variant="link">
                    停止定时采样
                  </Button>
                )}
              </p>
            )}
            {row.url && <p className="select-text break-all text-xs">{row.url}</p>}
            {row.checked_at && (
              <p className="text-sm">
                {formatTimestamp(row.checked_at)} ·{' '}
                {Object.entries(row.counts ?? {})
                  .map(([key, n]) => metrics[key] + ' ' + n)
                  .join(' · ') || '没有可核实的公开计数'}
              </p>
            )}
          </div>
        )
      })}
    </section>
  )
}
