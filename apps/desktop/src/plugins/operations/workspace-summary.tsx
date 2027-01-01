import { Badge, Button, Codicon, formatTimestamp, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { CarryoverLink, type CarryoverSummary } from './carryover-inbox'
import { DataDialog } from './data-dialog'
import { PlanDialogButton } from './plan-dialog'
import { type PlanRerun, PlanRerunButton } from './plan-rerun'
import { Problem } from './simple-problem'
import { destinations } from './task-destinations'
import { useOwnerContext } from './use-owner-context'
import { $workspaces, ownerKey, scopePath, type WorkspaceCatalog } from './workspace-state'

interface DispatchIncident {
  state: 'blocked' | 'recovered'
  reason?: string
  failures: number
  detail: string
  since: string
  last_at: string
  recovered_at?: string
}

export interface SummaryRow {
  dispatch?: DispatchIncident
  busy?: boolean
  rerun?: PlanRerun | null
  unavailable?: boolean
  waiting_window?: boolean
  blocker?: {
    kind: 'verify_model' | 'files' | 'folder' | 'providers' | 'task_detail'
    stage: string
    detail: string
    at?: string | null
  } | null
  unverified?: { count: number; oldest_day: string | null }
  carryover?: CarryoverSummary
  report_gaps?: { count: number; oldest_day: string | null }
  version: number
  id: string
  business_id: string
  name: string
  enabled: boolean
  paused: boolean
  archived: number
  business_paused?: boolean
  business_archived?: boolean
  counts: Record<string, number>
  running: { stage: string; detail: string }[]
  latest?: { state: string; detail: string }
}

export function useWorkspaceSummary(ctx: PluginContext, catalog?: WorkspaceCatalog, enabled = true, revision = 0) {
  const [rows, setRows] = useState<SummaryRow[]>([])
  const [error, setError] = useState('')
  const requests = useRef({ issued: 0, applied: 0 }).current

  const refresh = useCallback(async () => {
    const id = ++requests.issued

    try {
      const result = await ctx.rest<{ items: SummaryRow[] }>('/workspaces/summary')

      if (!Array.isArray(result.items)) {
        throw new Error('业务汇总接口不可用，请更新 Server')
      }

      if (id > requests.applied) {
        requests.applied = id
        setRows(result.items)
        setError('')
      }
    } catch (reason) {
      if (id > requests.applied) {
        requests.applied = id
        setError(String(reason))
      }
    }
  }, [ctx, requests])

  useEffect(() => {
    if (!enabled) {
      return
    }

    void refresh()
    const timer = setInterval(() => void refresh(), 10000)

    return () => {
      requests.applied = ++requests.issued
      clearInterval(timer)
    }
  }, [refresh, catalog, requests, enabled, revision])

  return { rows, error, refresh }
}

function TopicControls({
  ctx,
  row,
  disabled,
  refresh
}: {
  ctx: PluginContext
  row: SummaryRow
  disabled: boolean
  refresh: () => Promise<void>
}) {
  const pending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState({ text: '', error: false })
  const paused = row.paused || !row.enabled

  const control = async (action: 'pause' | 'resume' | 'run') => {
    if (pending.current || disabled) {
      return
    }

    pending.current = true
    setBusy(true)
    setFeedback({ text: '', error: false })
    const path = scopePath('/plan/control', { business_id: row.business_id, topic_id: row.id })

    try {
      const result = await ctx.rest<{ detail?: string }>(path, {
        method: 'POST',
        body: { action, version: row.version, ...(action === 'run' && { request_id: crypto.randomUUID() }) }
      })

      if (action === 'run') {
        setFeedback({ text: result.detail || '已请求继续今日任务', error: false })
      }
    } catch (reason) {
      setFeedback({ text: String(reason), error: true })
    } finally {
      await refresh()
      pending.current = false
      setBusy(false)
    }
  }

  return (
    <>
      <Button
        disabled={disabled || busy}
        onClick={() => void control(paused ? 'resume' : 'pause')}
        size="sm"
        variant="outline"
      >
        {paused ? (row.enabled ? '恢复' : '启用') : '暂停'}
      </Button>
      <Button disabled={disabled || busy || paused} onClick={() => void control('run')} size="sm" variant="outline">
        继续任务
      </Button>
      <PlanRerunButton ctx={ctx} disabled={disabled || busy || paused} refresh={refresh} row={row} />
      {feedback.text && (
        <p className="basis-full text-xs" role={feedback.error ? 'alert' : 'status'}>
          {feedback.text}
        </p>
      )}
    </>
  )
}

function DispatchStatus({ issue }: { issue?: DispatchIncident }) {
  if (!issue) {
    return null
  }

  const waiting = issue.reason === 'busy'

  if (issue.state === 'recovered' && issue.recovered_at) {
    return (
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>调度检查已恢复 · {formatTimestamp(issue.recovered_at)}</span>
        <p>此前调度受阻 {issue.failures} 次，原任务结果仍需核对。</p>
        <DataDialog label={waiting ? '此前的等待原因' : '此前的错误'}>
          <p>
            {issue.detail} · 最近受阻于 {formatTimestamp(issue.last_at)}
          </p>
        </DataDialog>
      </div>
    )
  }

  return (
    <div className="space-y-1 rounded border p-2">
      <p className="font-medium">{waiting ? '调度等待 · 连续受阻' : '调度受阻 · 共'} {issue.failures} 次</p>
      <p>{issue.detail}</p>
      <p className="text-xs text-muted-foreground">
        首次 {formatTimestamp(issue.since)} · 最近 {formatTimestamp(issue.last_at)}
      </p>
    </div>
  )
}

function TopicAttention({ row, go }: { row: SummaryRow; go: (path: string) => void }) {
  const { blocker, carryover, unverified } = row
  const destination = blocker && destinations[blocker.kind]

  return (
    <>
      <DispatchStatus issue={row.dispatch} />
      {blocker && destination && (
        <p>
          {blocker.detail} {blocker.at && formatTimestamp(blocker.at)}
          <Button onClick={() => go(destination[1])} size="sm" variant="link">
            {destination[0]}
          </Button>
        </p>
      )}
      {!!unverified?.count && (
        <Button onClick={() => go('/content?tab=published&status=unverified')} size="sm" variant="link">
          待核验发布 {unverified.count} 条 · 最早 {unverified.oldest_day}
        </Button>
      )}
      <CarryoverLink go={go} summary={carryover} />
      {!!row.report_gaps?.count && (
        <Button onClick={() => go('/overview?tab=reports')} size="sm" variant="link">
          待生成日报 {row.report_gaps.count} 份 · 最早 {row.report_gaps.oldest_day}
        </Button>
      )}
    </>
  )
}

function summaryStatus(row: SummaryRow, archived: boolean, businessPaused: boolean) {
  return archived
    ? '已归档'
    : businessPaused
      ? '业务已暂停'
      : row.paused
        ? '本主题已暂停'
        : row.running.length
          ? '执行中'
          : row.enabled && row.waiting_window
            ? '等待运营时段'
            : row.enabled
              ? '计划已启用'
              : row.version
                ? '计划已保存'
                : '待配置'
}

export function WorkspaceSummary({
  ctx,
  showAll = false,
  revision
}: {
  ctx: PluginContext
  showAll?: boolean
  revision: number
}) {
  const owner = useValue(host.state.requestOwner)
  const current = useValue($workspaces)[ownerKey(owner)]
  const [all, setAll] = useState(showAll)
  const bound = useOwnerContext(ctx, owner)
  const { rows, error, refresh } = useWorkspaceSummary(bound, undefined, true, revision)

  const visible = rows.filter(r => all || r.business_id === current?.selected?.business_id)

  return (
    <section aria-label="业务运行汇总" className="space-y-3">
      <header className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto flex items-center gap-2 font-semibold">
          <Codicon className="text-primary" name="organization" />
          业务运行汇总
        </h2>
        <div className="flex rounded-lg bg-muted/60 p-0.5">
          <Button aria-pressed={!all} onClick={() => setAll(false)} size="sm" variant={!all ? 'secondary' : 'ghost'}>
            当前业务
          </Button>
          <Button aria-pressed={all} onClick={() => setAll(true)} size="sm" variant={all ? 'secondary' : 'ghost'}>
            全部业务
          </Button>
        </div>
      </header>
      {error && <Problem error={error} />}
      {!error && !visible.length && <p className="text-xs text-muted-foreground">暂无主题记录</p>}
      {!!visible.length && (
        <div className="max-h-80 divide-y divide-(--ui-stroke-tertiary) overflow-y-auto rounded-xl border border-(--ui-stroke-tertiary)">
          {visible.map(row => {
            const business = current?.catalog?.businesses.find(b => b.id === row.business_id)

            if (row.unavailable) {
              return (
                <article className="space-y-2 rounded border p-3" key={row.id}>
                  <span>
                    {business?.name} / {row.name}
                  </span>
                  <p>{row.busy && row.dispatch?.reason !== 'busy' ? '数据库正忙，暂时读不到主题状态。' : '主题状态暂不可用'}</p>
                  <DispatchStatus issue={row.dispatch} />
                  <Button onClick={() => void refresh()} size="sm" variant="link">
                    刷新状态
                  </Button>
                </article>
              )
            }

            const go = (path: string) =>
              host.navigate(scopePath(path, { business_id: row.business_id, topic_id: row.id }))

            const archived = Boolean(row.archived || (row.business_archived ?? business?.archived))
            const businessPaused = Boolean(row.business_paused ?? business?.paused)
            const status = summaryStatus(row, archived, businessPaused)

            return (
              <article
                className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-2 p-3 [overflow-wrap:anywhere]"
                key={row.id}
              >
                <div className="min-w-[min(100%,15rem)] flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">
                      {all && business ? business.name + ' / ' : ''}
                      {row.name}
                    </span>
                    <Badge
                      variant={
                        status === '执行中' || status === '计划已启用'
                          ? 'success'
                          : status === '本主题已暂停'
                            ? 'warn'
                            : 'muted'
                      }
                    >
                      {status}
                    </Badge>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground">
                    <Button onClick={() => go('/materials?tab=sources')} size="inline" variant="link">
                      {row.counts.source || 0} 条采集来源
                    </Button>
                    <span>{row.counts.content || 0} 篇内容</span>
                    <span>{row.counts.report || 0} 份日报</span>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  <PlanDialogButton
                    archived={archived}
                    businessId={row.business_id}
                    ctx={ctx}
                    name={row.name}
                    owner={owner}
                    topicId={row.id}
                    variant="ghost"
                  >
                    编辑计划
                  </PlanDialogButton>
                  {!archived && row.version > 0 && (
                    <TopicControls
                      ctx={bound}
                      disabled={businessPaused || Boolean(error)}
                      key={JSON.stringify([ownerKey(owner), row.business_id, row.id])}
                      refresh={refresh}
                      row={row}
                    />
                  )}
                </div>
                <div className="flex basis-full flex-wrap items-center gap-2 text-xs empty:hidden">
                  <TopicAttention go={go} row={row} />
                  {row.running.map(run => (
                    <p key={run.stage}>
                      <Codicon name="loading" spinning /> {run.detail}
                    </p>
                  ))}
                </div>
              </article>
            )
          })}
        </div>
      )}
    </section>
  )
}
