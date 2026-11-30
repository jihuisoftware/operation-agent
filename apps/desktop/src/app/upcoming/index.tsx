import { useStore } from '@nanostores/react'
import { useCallback, useState } from 'react'
import { Link } from 'react-router'

import { $apiRequestScope, hermesApiAs, resolveOwnerNow } from '@/api/client'
import { Button } from '@/components/ui/button'
import type { CronJob } from '@/types/hermes'

import { useTaskPoll } from '../cron/use-task-poll'

interface PlannedJob {
  job_id: string
  name: string
  instant: string
  plan: string
  state: string
  intent: string
  script?: string
  no_agent: boolean
}

export function UpcomingView({ running = [] }: { running?: CronJob[] }) {
  const scope = useStore($apiRequestScope)
  const owner = resolveOwnerNow({ ...scope, profile: scope.profile || 'default' })

  return <OwnedUpcoming key={JSON.stringify(owner)} owner={owner} running={running} />
}

function OwnedUpcoming({ owner: initialOwner, running }: { owner: ReturnType<typeof resolveOwnerNow>; running: CronJob[] }) {
  const [owner] = useState(initialOwner)
  const load = useCallback(() => hermesApiAs<{ jobs: PlannedJob[] }>(owner, { path: '/api/cron/upcoming' }), [owner])
  const { data, error, refresh } = useTaskPoll(load)
  const [pending, setPending] = useState<string | null>(null)
  const [actionError, setActionError] = useState('')

  const cancel = async (job: PlannedJob) => {
    setPending(job.job_id); setActionError('')

    try {
      await hermesApiAs(owner, { path: `/api/cron/jobs/${encodeURIComponent(job.job_id)}/cancel-next`, method: 'POST',
        body: { instant: job.instant, plan: job.plan } })
    } catch (reason) { setActionError(String(reason)) } finally { refresh(); setPending(null) }
  }

  const next = data?.jobs.filter(job => job.state !== 'claimed' && !running.some(active =>
    active.id === job.job_id && active.active_execution?.scheduled_instant === job.instant))
  return (
    <section aria-label="其他定时任务 · 下一次执行" className="space-y-3" data-queue-section="upcoming">
      <h3 className="font-medium">其他定时任务 · 下一次执行</h3>
      {(error || actionError) && <p role="alert">{actionError || error} <Button onClick={refresh} variant="link">刷新队列</Button></p>}
      {!data && !error && <p>正在读取任务…</p>}
      {next?.length === 0 && <p className="text-muted-foreground">没有其他待执行任务。</p>}
      {next?.map(job => (
        <details className="space-y-3" key={`${job.job_id}:${job.instant}`} open>
          <summary className="cursor-pointer font-medium">{job.name} · {new Date(job.instant).toLocaleString()}</summary>
          <p>{job.state === 'cancelled' ? '已取消本次执行' : '待执行'}</p>
          <details><summary className="cursor-pointer">执行步骤：{job.no_agent ? '运行脚本' : '执行 Agent 任务'}</summary>
            <pre className="mt-2 select-text whitespace-pre-wrap break-words font-sans">{job.intent}</pre>
            {job.script && !job.no_agent && <p>先执行准备脚本：{job.script}</p>}
            <p className="text-muted-foreground">该任务按一个执行单元调度。Agent 在运行中产生的工具调用将在实时状态中展示。</p>
          </details>
          <Link className="mr-2 text-primary hover:underline" to={'/cron?' + new URLSearchParams({ tab: 'jobs', job: job.job_id })}>查看定时任务</Link>
          <Button disabled={pending !== null || job.state !== 'pending'} onClick={() => void cancel(job)} size="sm" variant="outline">
            {pending === job.job_id ? '正在取消…' : '取消本次步骤'}
          </Button>
        </details>
      ))}
    </section>
  )
}
