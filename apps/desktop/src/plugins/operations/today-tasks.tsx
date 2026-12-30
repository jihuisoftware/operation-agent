import { Button, Codicon, formatTimestampMinute, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { stageLabels } from './blueprint-types'
import { PlanProgress } from './plan-progress'
import { readableError } from './simple-problem'
import { destinations } from './task-destinations'
import { type OperationScope, scopePath } from './workspace-state'

interface DailyAction {
  kind: keyof typeof destinations | 'continue' | 'retry_organize'
  lane?: string
  failed_id?: string
  day?: string
  stage: string
  detail: string
}

interface Guidance {
  status: string
  actions: DailyAction[]
}

interface Run {
  stage: string
  slot: string
  state: string
  detail: string
}
interface Daily {
  blocker?: DailyAction | null
  guidance?: Guidance
  scope?: OperationScope
  version: number
  day: string
  topic: string
  goal: number
  completed: number
  window: string[]
  manuscripts?: { root_id: string; content_id: string | null; title: string }[]
  next_window_at?: string | null
  timezone?: string
  next_poll: string | null
  can_run: boolean
  open: boolean
  enabled: boolean
  waiting_topic: boolean
  runs: Run[]
  reasons: Record<string, string[]>
  usage: { source: number; source_limit: number; model: number; model_limit: number | null; unit: string }
  queue: { content_id: string; publish_at: string | null; state: string; detail: string }[]
}

const sections = [
  {
    title: '审核稿件',
    icon: 'file-text',
    stages: ['research', 'peer_study', 'organize', 'analytics', 'industry', 'topics', 'content'],
    path: '/content?tab=drafts'
  },
  { title: '消息处理', icon: 'comment', stages: ['dm', 'follow'], path: '/interactions?tab=messages' },
  { title: '主动评论', icon: 'comment-discussion', stages: ['comments'], path: '/interactions?tab=comment' }
]

const states: Record<string, string> = {
  completed: '已完成',
  running: '执行中',
  skipped: '已跳过',
  failed: '失败',
  paused: '已暂停',
  needs_attention: '待处理',
  cancelled: '已取消',
  interrupted: '已中断'
}

// Older gateways only report a topic shortfall and whether daily work is available.
function legacyGuidance(data: Daily): Guidance {
  const status = data.waiting_topic ? '等待新选题或资料' : '等待后台推进今日任务'

  if (!data.enabled || !data.open) {
    return { status: data.enabled ? '当前在运营时段外' : '计划已暂停', actions: [] }
  }

  return {
    status,
    actions: data.can_run || data.completed < data.goal ? [{ kind: 'continue', stage: 'content', detail: status }] : []
  }
}

function extraBlocker(data: Daily, primary?: DailyAction) {
  return data.blocker?.kind === 'task_detail' && primary?.kind !== 'task_detail' ? data.blocker : null
}

export function TodayTasks({ ctx }: { ctx: PluginContext }) {
  const [data, setData] = useState<Daily | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  useEffect(() => {
    let current = true

    let loading = false

    const load = () => {
      if (loading) {
        return
      }
      loading = true
      void ctx
        .rest<Daily>('/today')
        .then(d => {
          if (current) {
            setData(d)
            setError('')
          }
        })
        .catch(e => {
          if (current) {
            setError(String(e))
          }
        })
        .finally(() => {
          loading = false
        })
    }

    void load()
    const timer = setInterval(load, 15000)

    return () => {
      current = false
      clearInterval(timer)
    }
  }, [ctx, revision])

  async function resume(action?: DailyAction) {
    if (!data) {
      return
    }
    setBusy(true)

    try {
      const receipt = await ctx.rest<{ detail?: string }>(
        action?.kind === 'verify_model' ? '/plan/verify-model' : '/plan/control',
        {
          method: 'POST',
          body: {
            action: action?.kind ?? 'run',
            version: data.version,
            request_id: crypto.randomUUID(),
            ...(action && { day: action.day, failed_id: action.failed_id, lane: action.lane })
          },
          timeoutMs: 1_800_000
        }
      )

      setNotice(receipt.detail || '已请求继续今日任务')
      refresh(n => n + 1)
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const go = (path: string) => host.navigate(data?.scope ? scopePath(path, data.scope) : path)
  const guidance = data && (data.guidance ?? legacyGuidance(data))
  const [primary, ...secondary] = guidance?.actions ?? []
  const blocker = data && extraBlocker(data, primary)

  function actionButton(action: DailyAction) {
    if (action.kind === 'retry_organize') {
      return (
        <Button disabled={busy} onClick={() => void resume(action)}>
          重试资料整理
        </Button>
      )
    }

    if (action.kind === 'verify_model' || action.kind === 'providers') {
      return (
        <>
          <Button
            disabled={busy}
            onClick={() => void resume({ ...action, kind: 'verify_model', lane: action.lane ?? 'text' })}
          >
            验证并继续
          </Button>
          <Button onClick={() => go(destinations.providers[1])} variant="link">
            检查模型配置
          </Button>
        </>
      )
    }

    if (action.kind === 'continue') {
      return (
        <Button disabled={busy} onClick={() => void resume()}>
          {busy ? '正在提交…' : '继续今日任务'}
        </Button>
      )
    }

    const [label, path] = destinations[action.kind]

    return <Button onClick={() => go(path)}>{label}</Button>
  }

  function sectionActions(stages: readonly string[]) {
    return secondary
      .filter(item => stages.includes(item.stage))
      .map(item => (
        <div className="flex flex-wrap items-center gap-2" key={item.stage}>
          <span>{item.detail}</span>
          {actionButton(item)}
        </div>
      ))
  }

  return (
    <section aria-label="今日任务" className="@container mx-auto min-w-0 space-y-4 text-sm [overflow-wrap:anywhere]">
      {error && <p role="alert">{readableError(error)}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data && !error && <p role="status">正在读取今日任务…</p>}
      {data && guidance && (
        <>
          <header className="space-y-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-base font-semibold">
                {data.topic} · {data.day}
              </h2>
              <span className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
                <Codicon name="clock" />
                运营时段 {data.window.join(' – ')}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-4 rounded-xl bg-linear-to-r from-primary/[0.08] to-primary/[0.025] px-5 py-4">
              <PlanProgress done={data.completed} label="今日成稿进度" total={data.goal} />
              <div className="min-w-0 flex-1 basis-44 space-y-1">
                <p className="text-base font-semibold tabular-nums">
                  今日已成稿 {data.completed}/{data.goal} 篇
                </p>
                <p className="text-(--ui-text-secondary)">{primary?.detail || guidance.status}</p>
                {data.next_window_at && (
                  <p className="text-xs text-muted-foreground">
                    下次开始{' '}
                    {new Date(data.next_window_at).toLocaleString('zh-CN', {
                      timeZone: data.timezone,
                      month: 'numeric',
                      day: 'numeric',
                      hour: '2-digit',
                      minute: '2-digit',
                      hour12: false
                    })}
                    （{data.timezone}）
                  </p>
                )}
              </div>
              {primary && actionButton(primary)}
              {blocker && actionButton(blocker)}
            </div>
            <Manuscripts go={go} items={data.manuscripts} />
          </header>
          <section className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">待发布 · {data.queue.length}</h3>
              <Button onClick={() => go('/accounts?view=schedule')} size="sm" variant="ghost">
                账号排期
                <Codicon name="chevron-right" />
              </Button>
            </div>
            {sectionActions(['publish'])}
            {!data.queue.length && <p className="text-muted-foreground">暂无待发布稿件</p>}
            {data.queue.map(r => (
              <div className="flex flex-wrap items-baseline gap-x-3 py-1" key={r.content_id}>
                <Button
                  onClick={() => go('/content?tab=pending&record=' + encodeURIComponent(r.content_id))}
                  size="inline"
                  variant="link"
                >
                  <Codicon name="calendar" />
                  {r.publish_at ? formatTimestampMinute(r.publish_at) : '等待排期'}
                </Button>
                <span className="min-w-0 flex-1 basis-40">{r.detail}</span>
              </div>
            ))}
          </section>
          <div className="divide-y divide-(--ui-stroke-tertiary)">
            {sections.map(s => (
              <section className="space-y-1 py-3" key={s.title}>
                <div className="flex flex-wrap items-center gap-2">
                  <Codicon className="text-primary" name={s.icon} />
                  <Button onClick={() => go(s.path)} size="inline" variant="ghost">
                    {s.title}
                    <Codicon name="chevron-right" />
                  </Button>
                  {s.title === '消息处理' && data.next_poll && (
                    <span className="ml-auto text-xs text-muted-foreground">
                      下次收件 {formatTimestampMinute(data.next_poll)}
                    </span>
                  )}
                </div>
                {sectionActions(s.stages)}
              </section>
            ))}
          </div>
          <details className="border-t border-(--ui-stroke-tertiary) pt-3 text-muted-foreground">
            <summary className="cursor-pointer">今日用量与最近执行结果</summary>
            <div className="mt-2 space-y-2">
              <p>
                采集已用 {data.usage.source}/{data.usage.source_limit} 次 · 模型已用 {data.usage.model}/
                {data.usage.model_limit === null ? '不限 Token' : `${data.usage.model_limit} ${data.usage.unit}`}
              </p>
              {data.runs.length === 0 && <p>今天暂无日常执行记录</p>}
              {data.runs.map(run => (
                <p key={run.stage + ':' + run.slot}>
                  {run.slot === 'daily:outreach' ? '主动评论' : stageLabels[run.stage]} ·{' '}
                  {states[run.state] || run.state}
                  {run.detail && ` · ${run.detail}`}
                </p>
              ))}
            </div>
          </details>
        </>
      )}
    </section>
  )
}

function Manuscripts({ items, go }: { items: Daily['manuscripts']; go: (path: string) => void }) {
  function manuscriptLink(m: NonNullable<Daily['manuscripts']>[number], label: string) {
    const id = m.content_id

    return id ? (
      <Button onClick={() => go('/content?tab=drafts&record=' + encodeURIComponent(id))} variant="link">
        {label}
      </Button>
    ) : (
      <span>{m.title} · 仅有历史成稿记录</span>
    )
  }

  if (!items?.length) {return null}
  if (items.length === 1) {return manuscriptLink(items[0], '查看今日稿件')}
  return (
    <details>
      <summary className="cursor-pointer">查看今日稿件</summary>
      <ul>
        {items.map(m => (
          <li key={m.root_id}>{manuscriptLink(m, m.title)}</li>
        ))}
      </ul>
    </details>
  )
}
