import { Button, type CronBlueprintOwner, host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { identityHints } from './scheduled-inboxes'
import { taskName, taskResult, type WebReceipt } from './web-automation/activity-labels'
import { type OperationScope, scopeKey, scopePath } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  scope: OperationScope
  topic: string
}

const inbox = {
  selected: '已选定时收件',
  changed: '收件账号需重新核对',
  no_sources: '未启用对应通知栏目',
  off: '未选定时收件'
}

interface Platform {
  site: string
  name: string
  verified_account: boolean
  distribution: boolean
  inbox: keyof typeof inbox
  inbox_issue?: keyof typeof identityHints
  drafts: boolean
  draft_priority?: number | null
  receipts: WebReceipt[]
}

interface Snapshot {
  worker_online: boolean
  enabled: boolean
  held: boolean
  replies: boolean
  platforms: Platform[]
}

function DraftOrder({ data }: { data: Snapshot }) {
  if (!data.enabled || data.held) {return null}

  const sites = data.platforms.filter(row => row.drafts && row.verified_account && row.inbox === 'selected'
    && row.draft_priority && row.draft_priority > 0).sort((a, b) => a.draft_priority! - b.draft_priority!)

  if (sites.length < 2) {return null}

  return <div className="space-y-1 text-xs">
    <p className="break-words font-medium">下轮拟稿顺序 · {sites.map(site => site.name).join(' → ')}</p>
    <p className="text-muted-foreground">跳过没有合适新评论的站点，每站先选一条，再轮流补足。每轮最多尝试 3 条，未选中的评论留待人工处理。</p>
  </div>
}

function Site({ row, scope }: { row: Platform; scope: OperationScope }) {
  const history = scopePath('/content?tab=distribution&platform=' + encodeURIComponent(row.site), scope)

  return (
    <div aria-label={row.name} className="space-y-1 border-t border-(--ui-stroke-tertiary) py-2" role="group">
      <div className="flex flex-wrap items-center gap-2">
        <strong className="break-all">{row.name}</strong>
        <span>{row.verified_account ? '已识别账号' : '请先核实登录账号'}</span>
        {row.site !== 'xiaohongshu' && (
          <Button className="ml-auto" onClick={() => host.navigate(history)} size="sm" variant="link">
            查看分发记录
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        {inbox[row.inbox]}
        {row.drafts && (row.inbox === 'selected' ? ' · 已选自动拟稿' : ' · 自动拟稿已暂停')} ·{' '}
        {row.site === 'xiaohongshu'
          ? '小红书发布单独审核'
          : row.distribution
            ? '跨平台分发已开启，逐稿批准'
            : '跨平台分发未开启'}
      </p>
      {row.inbox_issue && <p className="text-xs">{identityHints[row.inbox_issue]}</p>}
      {row.receipts.length === 0 && <p className="text-xs text-muted-foreground">本次登录暂无匹配的任务记录</p>}
      {row.receipts.map(receipt => (
        <div className="flex flex-wrap items-baseline gap-x-2 text-xs" key={receipt.intent}>
          <span>{taskName(receipt.intent)}</span>
          <span
            className={
              ['unknown', 'submitted', 'blocked', 'failed', 'partial'].includes(receipt.state) ? 'font-semibold' : ''
            }
          >
            {taskResult(receipt)}
          </span>
          <time className="ml-auto text-muted-foreground" dateTime={receipt.at}>
            {new Date(receipt.at).toLocaleString('zh-CN')}
          </time>
        </div>
      ))}
    </div>
  )
}

function Checks({ ctx, owner, scope, topic }: Props) {
  const [busy, setBusy] = useState(false)
  const [data, setData] = useState<Snapshot>()
  const [error, setError] = useState('')

  async function refresh() {
    setBusy(true)
    setError('')

    try {
      const result = await ctx.rest<Snapshot>(scopePath('/platforms/task-checks', scope), { owner })
      setData(result)
    } catch {
      setData(undefined)
      setError('暂时无法核对，请检查当前业务和后台版本后重试。')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="网页任务核对" className="my-3 space-y-2 text-sm">
      <div className="flex items-center gap-2">
        <Button disabled={busy} onClick={() => void refresh()} size="sm" variant="outline">
          {data ? '刷新网页任务' : '核对网页任务'}
        </Button>
        {data && (
          <Button disabled={busy} onClick={() => setData(undefined)} size="sm" variant="ghost">
            收起核对结果
          </Button>
        )}
      </div>
      {busy && <p role="status">正在读取本机记录…</p>}
      {error && <p role="alert">{error}</p>}
      {data && (
        <div className="space-y-2 rounded-lg border p-3">
          <p className="font-medium">
            {topic} · {data.enabled ? '计划已启用' : '计划未启用或已暂停'} ·{' '}
            {data.worker_online ? '执行窗口在线' : '执行窗口离线'}
            {data.held && ' · 网页操作受限'}
          </p>
          <p className="text-xs text-muted-foreground">
            {data.replies ? '计划允许回复，仍需逐条核对。' : '计划未授权回复。'}
            仅从本主题最近 100
            次网页执行中选取当前登录范围下各类任务的最近一次。时间为任务开始时间。回执仅说明当次结果，核对不会访问网站、领取任务或发送内容。
          </p>
          <DraftOrder data={data} />
          {data.platforms.map(row => (
            <Site key={row.site} row={row} scope={scope} />
          ))}
        </div>
      )}
    </section>
  )
}

export function PlatformTaskChecks(props: Props) {
  return <Checks key={scopeKey(props.owner, props.scope)} {...props} />
}
