import { Button, type CronBlueprintOwner, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

interface PlannedStep {
  readiness?: { ready: boolean; reasons: string[] }
  day: string
  stage: string
  slot: string
  batch_id?: string
  due: string | null
  state: string
  title: string
  intent: string
  execution_id: string | null
}
interface UpcomingData {
  version: number
  topic: string
  timezone: string
  paused: boolean
  steps: PlannedStep[]
  manual: PlannedStep[]
  day?: string
  tomorrow?: string
  running?: { id: string; title: string; started: string; detail: string; batch_id?: string }[]
}

function stepTiming(step: PlannedStep, timeZone: string) {
  if (step.batch_id) {return `手动批次 ${step.batch_id}`}

  if (step.execution_id) {return '手动执行'}
  const scheduled = step.slot === 'daily:close' || /^\d{2}:\d{2}$/.test(step.slot)

  if (!scheduled || !step.due) {return '等待调度'}

  return new Date(step.due).toLocaleTimeString('zh-CN', { timeZone, hour: '2-digit', minute: '2-digit', hour12: false })
}

export function UpcomingOperations({ ctx, owner, focus }: { ctx: PluginContext; owner: CronBlueprintOwner; focus?: 'running' | 'upcoming' }) {
  const [data, setData] = useState<UpcomingData | null>(null)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const activeSection = useRef<HTMLHeadingElement>(null)
  const pendingSection = useRef<HTMLHeadingElement>(null)
  const loaded = Boolean(data)
  useEffect(() => {
    if (focus && loaded) {
      const section = focus === 'running' ? activeSection : pendingSection
      section.current?.scrollIntoView?.({ block: 'start' })
    }
  }, [focus, loaded])
  useEffect(() => {
    let disposed = false
    let busy = false

    const refresh = async () => {
      if (busy || document.visibilityState === 'hidden') {
        return
      }

      busy = true

      try {
        const result = await ctx.rest<UpcomingData>('/upcoming', { owner })

        if (!disposed) {
          setData(result)
          setError('')
        }
      } catch (reason) {
        if (!disposed) {
          setError(String(reason))
        }
      } finally {
        busy = false
      }
    }

    void refresh()

    const timer = window.setInterval(() => {
      void refresh()
    }, 3000)

    document.addEventListener('visibilitychange', refresh)

    return () => {
      disposed = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [ctx, owner, revision])

  const cancel = async (step: PlannedStep) => {
    setPending(`${step.day}:${step.stage}:${step.slot}`)
    setActionError('')

    try {
      await ctx.rest('/upcoming/cancel', { owner, method: 'POST', body: { ...step, version: data?.version } })
    } catch (reason) {
      setActionError(String(reason))
    } finally {
      setRevision(value => value + 1)
      setPending(null)
    }
  }

  return (
    <section aria-label="运营待执行步骤" className="space-y-4">
      <h2 className="font-medium">每日运营 · {data?.topic || '当前运营计划'}</h2>
      <h3 className="font-medium" ref={activeSection}>正在执行</h3>
      {data?.running?.map(run => <p key={run.id}>
        {run.title} · {new Date(run.started).toLocaleString('zh-CN', { timeZone: data.timezone })} 开始
        {run.batch_id && ` · 手动批次 ${run.batch_id}`}{run.detail && ` · ${run.detail}`}
      </p>)}
      {data && !data.running?.length && <p>当前主题没有正在执行的步骤。</p>}
      <h3 className="font-medium" ref={pendingSection}>接下来</h3>
      {(error || actionError) && (
        <p className="select-text text-destructive" role="alert">
          更新或取消失败：{actionError || error} <Button onClick={() => setRevision(n => n + 1)} variant="link">刷新主题队列</Button>
        </p>
      )}
      {!data && !error && <p>正在读取运营计划…</p>}
      {data?.paused && <p>计划已暂停；以下步骤在恢复前不会执行。</p>}
      {data && data.steps.length + data.manual.length === 0 && <p>没有待执行的运营步骤。</p>}
      {data &&
        [
          { title: '当前手动批次', steps: data.manual },
          ...Array.from(new Set(data.steps.map(step => step.day))).map(day => ({
            title: `${day === data.tomorrow ? '明天 · ' : ''}${day} · ${data.timezone}`,
            steps: data.steps.filter(step => step.day === day)
          }))
        ]
          .filter(group => group.steps.length > 0)
          .map(group => (
            <details key={group.title} open>
              <summary className="cursor-pointer font-medium">{group.title}</summary>
              <div className="ml-6 mt-3 space-y-3">
                {group.steps.map(step => (
                  <div className="flex items-start justify-between gap-4" key={`${step.day}:${step.stage}:${step.slot}`}>
                    <details className="min-w-0 flex-1">
                      <summary className="cursor-pointer">
                        {stepTiming(step, data.timezone)} · {step.title} ·{' '}
                        {step.state === 'cancelled' ? '已取消' : step.state === 'skipped' ? '已跳过' : '待执行'}
                      </summary>
                      <p className="mt-2 select-text">{step.intent}</p>
                      {step.readiness && !step.readiness.ready && (
                        <p className="text-xs text-muted-foreground">待完善：{step.readiness.reasons.join('、')}</p>
                      )}
                    </details>
                    <Button
                      disabled={pending !== null || step.state !== 'pending'}
                      onClick={() => void cancel(step)}
                      size="sm"
                      variant="outline"
                    >
                      {pending === `${step.day}:${step.stage}:${step.slot}` ? '正在取消…' : '取消步骤'}
                    </Button>
                  </div>
                ))}
              </div>
            </details>
          ))}
    </section>
  )
}
