import { Button, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { stageLabels } from './blueprint-types'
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
    title: '内容生产',
    stages: ['research', 'peer_study', 'organize', 'analytics', 'industry', 'topics', 'content'],
    path: '/content?tab=drafts'
  },
  { title: '消息处理', stages: ['comments', 'dm', 'follow'], path: '/interactions?tab=messages' },
  { title: '主动评论', stages: [], path: '/interactions?tab=comment' }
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
    actions: data.can_run || data.completed < data.goal
      ? [{ kind: 'continue', stage: 'content', detail: status }] : []
  }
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
      if (loading) {return}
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
          if (current) {setError(String(e))}
        })
        .finally(() => { loading = false })
    }

    void load()
    const timer = setInterval(load, 15000)

    return () => {
      current = false
      clearInterval(timer)
    }
  }, [ctx, revision])

  async function resume(action?: DailyAction) {
    if (!data) {return}
    setBusy(true)

    try {
      const receipt = await ctx.rest<{ detail?: string }>(action?.kind === 'verify_model' ? '/plan/verify-model' : '/plan/control', {
        method: 'POST',
        body: { action: action?.kind ?? 'run', version: data.version, request_id: crypto.randomUUID(), ...(action && {day:action.day, failed_id:action.failed_id,lane:action.lane}) },
        timeoutMs: 1_800_000
      })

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

  function manuscriptLink(m: NonNullable<Daily['manuscripts']>[number], label: string) {
    const id = m.content_id

    return id
      ? <Button onClick={() => go('/content?tab=drafts&record=' + encodeURIComponent(id))} variant="link">{label}</Button>
      : <span>{m.title} · 仅有历史成稿记录</span>
  }

  function actionButton(action: DailyAction) {
    if (action.kind === 'retry_organize') {
      return <Button disabled={busy} onClick={() => void resume(action)}>重试资料整理</Button>
    }

    if (action.kind === 'verify_model' || action.kind === 'providers') {
      return <>
        <Button disabled={busy} onClick={() => void resume({ ...action, kind: 'verify_model', lane: action.lane ?? 'text' })}>验证并继续</Button>
        <Button onClick={() => go(destinations.providers[1])} variant="link">检查模型配置</Button>
      </>
    }

    if (action.kind === 'continue') {
      return <Button disabled={busy} onClick={() => void resume()}>{busy ? '正在提交…' : '继续今日任务'}</Button>
    }

    const [label, path] = destinations[action.kind]

    return <Button onClick={() => go(path)}>{label}</Button>
  }

  function sectionActions(stages: readonly string[]) {
    return secondary.filter(item => stages.includes(item.stage)).map(item => (
      <div className="flex flex-wrap items-center gap-2" key={item.stage}>
        <span>{item.detail}</span>{actionButton(item)}
      </div>
    ))
  }

  return (
    <section aria-label="今日任务" className="mx-auto max-w-4xl space-y-5 p-4 text-sm">
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data && !error && <p role="status">正在读取今日任务…</p>}
      {data && guidance && <>
        <header className="space-y-2">
          <h2 className="font-semibold">{data.topic} · {data.day}</h2>
          <p className="text-lg font-medium">今日已成稿 {data.completed}/{data.goal} 篇</p>
          {data.manuscripts?.length === 1 && manuscriptLink(data.manuscripts[0], '查看今日稿件')}
          {data.manuscripts && data.manuscripts.length > 1 && <details>
            <summary className="cursor-pointer">查看今日稿件</summary>
            <ul>{data.manuscripts.map(m => <li key={m.root_id}>{manuscriptLink(m, m.title)}</li>)}</ul>
          </details>}
          <p className="text-muted-foreground">运营时段 {data.window.join('–')}</p>
          <p>{primary?.detail || guidance.status}</p>
          {data.next_window_at && <p>下一运营窗口 {new Date(data.next_window_at).toLocaleString('zh-CN', {
            timeZone: data.timezone, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false
          })}（{data.timezone}）</p>}
          {primary && actionButton(primary)}
          {data.blocker?.kind === 'task_detail' && actionButton(data.blocker)}
        </header>
        {sections.map(s => (
          <section className="space-y-1" key={s.title}>
            <Button onClick={() => go(s.path)} variant="link">{s.title}</Button>
            {s.title === '消息处理' && data.next_poll && <p>下次收件检查 {formatTimestamp(data.next_poll)}</p>}
            {sectionActions(s.stages)}
          </section>
        ))}
        <section className="space-y-1">
          <Button onClick={() => go('/accounts')} variant="link">发布队列与账号排期</Button>
          {sectionActions(['publish'])}
          {data.queue.length === 0 && <p>当前没有等待发布的稿件</p>}
          {data.queue.map(r => (
            <p key={r.content_id}>
              <Button onClick={() => go('/content?tab=pending&record=' + encodeURIComponent(r.content_id))} variant="link">
                {r.publish_at ? formatTimestamp(r.publish_at) : '等待排期'}
              </Button>{' '}{r.detail}
            </p>
          ))}
        </section>
        <details className="border-t pt-3">
          <summary className="cursor-pointer">今日用量与最近执行结果</summary>
          <div className="mt-2 space-y-2">
            <p>采集已用 {data.usage.source}/{data.usage.source_limit} 次 · 模型已用 {data.usage.model}/
              {data.usage.model_limit === null ? '不限 Token' : `${data.usage.model_limit} ${data.usage.unit}`}</p>
            {data.runs.length === 0 && <p>今天暂无日常执行记录</p>}
            {data.runs.map(run => <p key={run.stage + ':' + run.slot}>
              {run.slot === 'daily:outreach' ? '主动评论' : stageLabels[run.stage]} · {states[run.state] || run.state}
              {run.detail && ` · ${run.detail}`}
            </p>)}
          </div>
        </details>
      </>}
    </section>
  )
}
