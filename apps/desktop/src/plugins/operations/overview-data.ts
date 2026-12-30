import { type CronBlueprintOwner, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { ActivityDay } from './activity-trend'
import type { PlanTime } from './blueprint-types'
import { $loginStatusRevision, type PlatformLogin } from './login-state'
import type { PauseOrigin } from './pause-details'
import type { StageRun } from './types'

export interface OverviewData {
  trend?: ActivityDay[]
  supports_model_usage?: boolean
  model_activity?: { roles: Record<string, number>; followups: number; exempt: number }
  scope?: { business_id: string; topic_id: string } | null
  day: string
  timezone: string
  updated_at: string
  version: number
  topic: string
  goal: string
  enabled: boolean
  paused: boolean
  online: boolean
  counts: { sources: number; sources_read: number; content: number; topics: number; published: number; interactions: number; model_calls: number }
  pending: { unverified: number; failed_today: number; inbox: number; content: number }
  runs: (StageRun & { pause?: PauseOrigin })[]
  publications: { content_state?: string | null; id: string; created: string; state: string; title: string | null; account_id: string | null; url: string | null }[]
  report: { id: string; created: string; day: string; headline?: string } | null
  schedule: PlanTime[]
  analysis?: { id: string; kind: string; created: string; detail: string }[]
  platforms: PlatformLogin[]
  platform_worker_online?: boolean
}

export function useOverview(ctx: PluginContext, owner: CronBlueprintOwner) {
  const [data, setData] = useState<OverviewData | null>(null)
  const [loadedFor,setLoadedFor]=useState<PluginContext>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const loginRevision = useValue($loginStatusRevision)
  useEffect(() => {
    let disposed = false
    let busy = false

    const refresh = async () => {
      if (busy) { return }
      busy = true

      try {
        const next = await ctx.rest<OverviewData>('/overview', { owner, timeoutMs: 10000 })

        if (!disposed) { setLoadedFor(ctx); setData(next); setError('') }
      } catch (error) {
        if (!disposed) { setError(String(error)) }
      } finally {
        busy = false
      }
    }

    const visibleRefresh = () => { if (!document.hidden) { void refresh() } }
    void refresh()
    const timer = setInterval(visibleRefresh, 5000)
    document.addEventListener('visibilitychange', visibleRefresh)

    return () => {
      disposed = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', visibleRefresh)
    }
  }, [ctx, owner, revision, loginRevision])

  return { revision, data: loadedFor===ctx?data:null, error, retry: () => setRevision(value => value + 1) }
}
