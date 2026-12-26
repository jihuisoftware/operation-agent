import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'

import { reviewError } from './publication-conflict'
import { workspaceLink } from './workspace-navigation'

const receipts = {
  automatic: '自动补生成成功',
  requested: '按申请补生成成功',
  verified: '已核对原日报，沿用原始快照',
  delayed: '已按原运营日补生成'
}

export interface CloseReceipt {
  mode: keyof typeof receipts
  attempts: number
}

export function ReportReceipt({ receipt }: { receipt: CloseReceipt }) {
  return <p className="text-sm text-muted-foreground">
    {receipts[receipt.mode]} · 日结共尝试 {receipt.attempts} 次
  </p>
}

const reasons = {
  automatic: '下次调度会自动补生成一次。',
  requested: '已申请补生成，等待调度。',
  dependency: '原流程的前置步骤未完成，请核对当天的执行记录。',
  ready: '已到日结时间，等待调度。',
  paused: '当前业务、主题或日报未启用，恢复后再检查。',
  budget: '已达到每日 Token 预算，等待预算恢复。',
  review: '自动补报已停止或规则已变化。请先核对执行记录，再决定是否重试。'
}

export interface MissingReport {
  day: string
  state: keyof typeof reasons
  last?: 'failed' | 'interrupted' | null
  attempts?: number
  ticket?: string
}

interface Props {
  ctx: PluginContext
  items: MissingReport[]
  refresh: () => void
  go: (path: string) => void
}

export function ReportRecovery({ ctx, items, refresh, go }: Props) {
  const busy = useRef(false)
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const [expanded, showAll] = useState(false)

  async function retry({ day, ticket }: MissingReport) {
    if (!ticket || busy.current) {return}

    busy.current = true
    setPending(day)
    setError('')

    try {
      await ctx.rest('/reports/retry', { method: 'POST', body: { day, ticket } })
      refresh()
    } catch (reason) {
      setError(reviewError(reason))
    } finally {
      setPending('')
      busy.current = false
    }
  }

  return <section aria-label="待生成的日报" className="space-y-2 rounded border p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-semibold">待生成的日报 · {items.length} 份</h2>
      <Button onClick={() => go(workspaceLink('history'))} size="sm" variant="link">核对执行记录</Button>
    </div>
    <p className="text-xs text-muted-foreground">补报只汇总当日已有记录，不重新执行发布、评论或其他运营任务。</p>
    <ul className="divide-y">
      {(expanded ? items : items.slice(0, 5)).map(item => (
        <li className="flex flex-wrap items-center gap-2 py-2" key={item.day}>
          <time dateTime={item.day}>{item.day}</time>
          {item.last && <span className="text-xs text-muted-foreground">
            第 {item.attempts} 次{item.last === 'interrupted' ? '中断' : '失败'}
          </span>}
          <span className="min-w-48 flex-1">{reasons[item.state]}</span>
          {item.state === 'review' && item.ticket && <Button
            aria-label={'补生成 ' + item.day + ' 的日报'}
            disabled={Boolean(pending)}
            onClick={() => void retry(item)} size="sm" variant="outline"
          >{pending === item.day ? '申请中…' : '仅补这份日报'}</Button>}
        </li>
      ))}
    </ul>
    {items.length > 5 && <Button onClick={() => showAll(!expanded)} size="sm" variant="link">
      {expanded ? '收起' : '查看全部待生成日报'}
    </Button>}
    {error && <p role="alert">{error}</p>}
  </section>
}
