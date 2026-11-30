import { useStore } from '@nanostores/react'
import { useCallback, useState } from 'react'

import { $apiRequestScope, hermesApiAs, resolveOwnerNow } from '@/api/client'
import { Button } from '@/components/ui/button'
import { formatTimestamp } from '@/lib/time'
import type { CronJob, StatusResponse } from '@/types/hermes'

import { TaskDetails } from '../cron/task-details'
import { useTaskPoll } from '../cron/use-task-poll'
import { UpcomingView } from '../upcoming'

import { AgentProcess } from './agent-process'
import { CronProcess } from './cron-process'

export function ActivityView() {
  const scope = useStore($apiRequestScope)
  const owner = resolveOwnerNow({ ...scope, profile: scope.profile || 'default' })

  return <OwnedActivity key={JSON.stringify(owner)} owner={owner} />
}

function OwnedActivity({ owner: initialOwner }: { owner: ReturnType<typeof resolveOwnerNow> }) {
  const [owner] = useState(initialOwner)

  const load = useCallback(() => hermesApiAs<CronJob[]>(owner, { path: '/api/cron/jobs?profile=' + encodeURIComponent(owner.profile || 'default') }), [owner])
  const { data, error, refresh } = useTaskPoll(load)
  const running = data?.filter(job => job.active_execution) ?? []
  const ordinary = running.filter(job => !job.managed_by)
  const [details, setDetails] = useState(false)

  return <div className="space-y-4">
    <AgentProcess owner={owner} />
    <section aria-label="定时任务执行过程" className="space-y-2">
      <h3 className="font-medium">正在运行的定时任务</h3>
      {error && <p role="alert">{error} <Button onClick={refresh} variant="link">刷新运行记录</Button></p>}
      {!data && !error && <p>正在读取运行记录…</p>}
      {data && !ordinary.length && <p>当前没有正在执行的普通定时任务。</p>}
      {ordinary.map(job => <JobProcess job={job} key={job.active_execution!.id} owner={owner} />)}
    </section>
    <UpcomingView running={running} />
    <details onToggle={event => setDetails(event.currentTarget.open)}>
      <summary className="cursor-pointer">运行详情</summary>
      {details && <><SystemStatus owner={owner} />{running.filter(job => job.managed_by).map(job =>
        <JobProcess job={job} key={job.active_execution!.id} owner={owner} />)}</>}
    </details>
  </div>
}

type Owner = ReturnType<typeof resolveOwnerNow>

function JobProcess({ job, owner }: { job: CronJob; owner: Owner }) {
  const [open, setOpen] = useState(false)
  const start = job.active_execution?.started_at ?? job.active_execution?.claimed_at

  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer">{job.name || job.id}{start && ' · ' + formatTimestamp(start)}</summary>
    {open && <><TaskDetails initiallyOpen jobId={job.id} profile={job.profile || owner.profile || 'default'} />
      {!job.no_agent && <CronProcess jobId={job.id} owner={owner} />}</>}
  </details>
}

function SystemStatus({ owner }: { owner: Owner }) {
  const load = useCallback(() => hermesApiAs<StatusResponse>(owner, { path: '/api/status' }), [owner])
  const { data, error, refresh } = useTaskPoll(load)

  return <div className="space-y-2">
    {error && <p role="alert">{error} <Button onClick={refresh} variant="link">刷新系统状态</Button></p>}
    {data && <p>Server：{data.gateway_running ? '运行中' : '未运行'} · Profile：{owner.profile} · 最近心跳：
      {data.gateway_updated_at ? formatTimestamp(data.gateway_updated_at) : '暂无'}
      {data.gateway_heartbeat_stale_s != null && ` · 心跳延迟 ${data.gateway_heartbeat_stale_s} 秒`}</p>}
  </div>
}
