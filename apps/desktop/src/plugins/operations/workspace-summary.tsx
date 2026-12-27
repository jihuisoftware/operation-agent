import { Badge, Button, Codicon, formatTimestamp, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { BusinessChat } from './business-chat'
import { PlanDialogButton } from './plan-dialog'
import { type PlanRerun, PlanRerunButton } from './plan-rerun'
import { destinations } from './task-destinations'
import { useOwnerContext } from './use-owner-context'
import { carryoverPath } from './workspace-navigation'
import { $workspaces, ownerKey, scopePath, type WorkspaceCatalog } from './workspace-state'

interface DispatchIncident {
  state: 'blocked' | 'recovered'
  failures: number
  detail: string
  since: string
  last_at: string
  recovered_at?: string
}

export interface SummaryRow {
  dispatch?: DispatchIncident
  rerun?: PlanRerun | null
  unavailable?: boolean
  waiting_window?: boolean
  blocker?: { kind: 'verify_model' | 'files' | 'folder' | 'providers' | 'task_detail'; stage: string; detail: string; at?: string | null } | null
  unverified?: { count: number; oldest_day: string | null }
  carryover?: { day: string; count: number; publications: number; interactions: number; oldest_day: string | null }
  report_gaps?: { count: number; oldest_day: string | null }
  version: number;
  id: string; business_id: string; name: string; enabled: boolean; paused: boolean; archived: number
  business_paused?: boolean; business_archived?: boolean
  counts: Record<string, number>; running: { stage: string; detail: string }[]; latest?: { state: string; detail: string }
}

export function useWorkspaceSummary(ctx: PluginContext, catalog?: WorkspaceCatalog, enabled = true) {
  const [rows, setRows] = useState<SummaryRow[]>([])
  const [error, setError] = useState('')
  const requests = useRef({ issued: 0, applied: 0 }).current

  const refresh = useCallback(async () => {
    const id = ++requests.issued

    try {
      const result = await ctx.rest<{ items: SummaryRow[] }>('/workspaces/summary')

      if (!Array.isArray(result.items)) { throw new Error('业务汇总接口不可用，请更新 Server') }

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
    if (!enabled) {return}
    void refresh()
    const timer = setInterval(() => void refresh(), 10000)

    return () => { requests.applied = ++requests.issued; clearInterval(timer) }
  }, [refresh, catalog, requests, enabled])

  return { rows, error, refresh }
}

function TopicControls({ ctx, row, disabled, refresh }: {
  ctx: PluginContext; row: SummaryRow; disabled: boolean; refresh: () => Promise<void>
}) {
  const pending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState({ text: '', error: false })
  const paused = row.paused || !row.enabled

  const control = async (action: 'pause' | 'resume' | 'run') => {
    if (pending.current || disabled) {return}
    pending.current = true
    setBusy(true)
    setFeedback({ text: '', error: false })
    const path = scopePath('/plan/control', { business_id: row.business_id, topic_id: row.id })

    try {
      const result = await ctx.rest<{ detail?: string }>(path, {
        method: 'POST',
        body: { action, version: row.version, ...(action === 'run' && { request_id: crypto.randomUUID() }) }
      })

      if (action === 'run') {setFeedback({ text: result.detail || '已请求继续今日任务', error: false })}
    } catch (reason) {
      setFeedback({ text: String(reason), error: true })
    } finally {
      await refresh()
      pending.current = false
      setBusy(false)
    }
  }

  return <>
    <Button disabled={disabled || busy} onClick={() => void control(paused ? 'resume' : 'pause')} size="sm" variant="outline">
      {paused ? '启用／恢复本主题' : '暂停本主题'}
    </Button>
    <Button disabled={disabled || busy || paused} onClick={() => void control('run')} size="sm" variant="outline">继续今日任务</Button>
    <PlanRerunButton ctx={ctx} disabled={disabled || busy || paused} refresh={refresh} row={row} />
    {feedback.text && <p className="basis-full text-xs" role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
  </>
}

function DispatchStatus({ issue }: { issue?: DispatchIncident }) {
  if (!issue) { return null }

  if (issue.state === 'recovered' && issue.recovered_at) {
    return <details className="text-xs text-muted-foreground">
      <summary className="cursor-pointer">调度检查已恢复 · {formatTimestamp(issue.recovered_at)}</summary>
      <p>此前调度失败 {issue.failures} 次，原任务结果仍需核对。</p>
      <p>{issue.detail} · 最近失败于 {formatTimestamp(issue.last_at)}</p>
    </details>
  }

  return <div className="space-y-1 rounded border p-2">
    <p className="font-medium">调度受阻 · 失败 {issue.failures} 次</p>
    <p>{issue.detail}</p>
    <p className="text-xs text-muted-foreground">
      首次 {formatTimestamp(issue.since)} · 最近 {formatTimestamp(issue.last_at)}
    </p>
  </div>
}

function TopicAttention({ row, go }: { row: SummaryRow; go: (path: string) => void }) {
  const { blocker, carryover, unverified } = row
  const destination = blocker && destinations[blocker.kind]

  return <>
    <DispatchStatus issue={row.dispatch} />
    {blocker && destination && <p>{blocker.detail} {blocker.at && formatTimestamp(blocker.at)}
      <Button onClick={() => go(destination[1])} size="sm" variant="link">{destination[0]}</Button></p>}
    {!!unverified?.count && <Button onClick={() => go('/content?tab=published&status=unverified')} size="sm" variant="link">
      待核验发布 {unverified.count} 条 · 最早 {unverified.oldest_day}</Button>}
    {!!carryover?.count && <div className="text-sm">
      <Button className="whitespace-normal text-left" onClick={() => go(carryoverPath(carryover.day))} size="sm" variant="link">
        跨日待核对 {carryover.count} 条 · 发布 {carryover.publications} · 互动 {carryover.interactions} · 最早 {carryover.oldest_day}
      </Button>
    </div>}
    {!!row.report_gaps?.count && <Button onClick={() => go('/overview?tab=reports')} size="sm" variant="link">
      待生成日报 {row.report_gaps.count} 份 · 最早 {row.report_gaps.oldest_day}</Button>}
  </>
}

function summaryStatus(row: SummaryRow, archived: boolean, businessPaused: boolean) {
  return archived ? '已归档' : businessPaused ? '业务已暂停' : row.paused ? '本主题已暂停' : row.running.length ? '执行中' : row.enabled && row.waiting_window ? '等待运营时段' : row.enabled ? '计划已启用' : row.version ? '计划已保存' : '待配置'
}

export function WorkspaceSummary({ ctx, showAll = false }: { ctx: PluginContext; showAll?: boolean }) {
  const owner = useValue(host.state.requestOwner)
  const current = useValue($workspaces)[ownerKey(owner)]
  const [all, setAll] = useState(showAll)
  const bound = useOwnerContext(ctx, owner)
  const { rows, error, refresh } = useWorkspaceSummary(bound)

  return <details className="space-y-3 rounded border p-3" open={showAll || undefined}><summary className="cursor-pointer font-medium"><Codicon name="organization" /> 业务运行汇总</summary>
    {current?.catalog?.businesses.filter(b=>b.id===current.selected?.business_id).map(b=><BusinessChat business={b} ctx={ctx} key={b.id} owner={owner} />)}
    <Button aria-pressed={all} onClick={() => setAll(!all)} size="sm" variant="ghost">{all ? '全部业务' : '当前业务'} · 点击切换范围</Button>
    {error && <p className="text-destructive" role="alert">{error}</p>}
    <div className="grid gap-3 sm:grid-cols-2">{rows.filter(r => all || r.business_id === current?.selected?.business_id).map(row => {
      const business = current?.catalog?.businesses.find(b => b.id === row.business_id)

      if (row.unavailable) {
        return <article className="space-y-2 rounded border p-3" key={row.id}>
          <span>{business?.name} / {row.name}</span>
          <p>主题状态暂不可用</p>
          <DispatchStatus issue={row.dispatch} />
          <Button onClick={() => void refresh()} size="sm" variant="link">刷新状态</Button>
        </article>
      }

      const go = (path: string) => host.navigate(scopePath(path, { business_id: row.business_id, topic_id: row.id }))
      const archived = Boolean(row.archived || (row.business_archived ?? business?.archived))
      const businessPaused = Boolean(row.business_paused ?? business?.paused)
      const status = summaryStatus(row, archived, businessPaused)

      return <article className="space-y-2 rounded border p-3" key={row.id}>
        <div className="flex items-center justify-between gap-2"><span>{business?.name} / {row.name}</span><Badge variant={status === '执行中' ? 'success' : 'muted'}>{status}</Badge></div>
        <p className="flex gap-4 text-muted-foreground"><Button onClick={() => go('/materials?tab=sources')} size="sm" variant="link"><Codicon name="library" /> {row.counts.source || 0} 条采集来源</Button><span><Codicon name="file-media" /> {row.counts.content || 0} 篇内容</span><span><Codicon name="report" /> {row.counts.report || 0} 份日报</span></p>
        <TopicAttention go={go} row={row} />
        {row.running.map(run => <p key={run.stage}><Codicon name="loading" spinning /> {run.detail}</p>)}
        <div className="flex flex-wrap items-center gap-2">
          <PlanDialogButton archived={archived} businessId={row.business_id} ctx={ctx} name={row.name} owner={owner} topicId={row.id} variant="ghost">
            打开运营计划
          </PlanDialogButton>
          {!archived && row.version > 0 && <TopicControls ctx={bound} disabled={businessPaused || Boolean(error)} key={JSON.stringify([ownerKey(owner), row.business_id, row.id])} refresh={refresh} row={row} />}
        </div>
      </article>
    })}</div>
  </details>
}
