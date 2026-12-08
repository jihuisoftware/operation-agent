import { useStore } from '@nanostores/react'
import { useEffect, useRef } from 'react'
import { Navigate, useLocation, useSearchParams } from 'react-router'

import { $apiRequestScope } from '@/api/client'
import { Button } from '@/components/ui/button'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { ContribBoundary, ContribRender } from '@/contrib/react/boundary'
import { useContributions } from '@/contrib/react/use-contributions'
import { CRON_BLUEPRINTS_AREA, type CronBlueprintContribution } from '@/sdk/cron'

import { ActivityView } from '../activity'

import { ContributedBlueprints } from './contributed-blueprints'

export function useTaskSection() {
  const [params, setParams] = useSearchParams()
  const entries = useContributions(CRON_BLUEPRINTS_AREA)
  const today = entries.some(e => (e.data as CronBlueprintContribution).renderToday)
  const recent = entries.some(e => (e.data as CronBlueprintContribution).renderRecent)
  const tab = params.get('tab') || (today && !params.has('historyView') && !params.has('job') ? 'today' : 'history')

  const section =
    (
      { recent: recent ? 'recent' : 'jobs', today: today ? 'today' : 'jobs', plan: 'legacy', blueprints: 'legacy', templates: 'blueprints', queue: 'queue', running: 'queue', upcoming: 'queue' } as Record<
        string,
        string
      >
    )[tab] || 'jobs'

  const setSection = (value: string) =>
    setParams(previous => {
      const next = new URLSearchParams(previous)
      next.set('tab', ({ blueprints: 'templates' } as Record<string, string>)[value] || value)

      next.delete('job')
      next.delete('section')
      next.delete('record')
      if (next.has('historyView')) {
        for (const key of ['historyView', 'day', 'business_id', 'topic_id', 'action']) { next.delete(key) }
      }

      return next
    })

  return [section, setSection, section === 'jobs' ? params.get('historyView') : null] as const
}

export function TaskSectionTabs({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const contributions = useContributions(CRON_BLUEPRINTS_AREA)
  const templates = contributions.some(entry => (entry.data as CronBlueprintContribution).render)
  return (
    <div className="overflow-x-auto px-4 py-2">
      <SegmentedControl
        onChange={onChange}
        options={[
          ...(contributions.some(e => (e.data as CronBlueprintContribution).renderToday) ? [{id:'today', label:'今日任务'}] : []),
          ...(templates ? [{ id: 'blueprints', label: '任务模板' }] : []),
          { id: 'queue', label: '执行队列' },
          ...(contributions.some(e => (e.data as CronBlueprintContribution).renderRecent) ? [{ id: 'recent', label: '最近执行' }] : []),
          { id: 'jobs', label: '定时任务' }
        ]}
        value={value}
      />
    </div>
  )
}

export function TaskSectionBody({ section }: { section: string }) {
  const entries = useContributions(CRON_BLUEPRINTS_AREA)

  if (section === 'today' || section === 'recent') {
    return <div className="min-h-0 flex-1 overflow-auto">{entries.map(entry => {
      const data = entry.data as CronBlueprintContribution
      const render = section === 'recent' ? data.renderRecent : data.renderToday

      return render && <ContribBoundary id={entry.id} key={entry.id}><ContribRender render={render} /></ContribBoundary>
    })}</div>
  }

  return <ExecutionQueue />
}

function ExecutionQueue() {
  const scope = useStore($apiRequestScope)
  const profile = scope.profile || 'default'
  const [params] = useSearchParams()
  const target = params.get('section') || params.get('tab')
  const focus = target === 'running' || target === 'upcoming' ? target : undefined
  const entries = useContributions(CRON_BLUEPRINTS_AREA)
  const hasQueue = entries.some(entry => (entry.data as CronBlueprintContribution).renderUpcoming)
  const otherTasks = useRef<HTMLElement>(null)
  useEffect(() => {
    if (hasQueue || !focus) {return}
    otherTasks.current?.querySelector(`[data-queue-section="${focus}"]`)?.scrollIntoView?.({ block: 'start' })
  }, [focus, hasQueue])

  return <section aria-label="执行队列" className="min-h-0 flex-1 space-y-6 overflow-auto p-4">
    {hasQueue && <ContributedBlueprints focus={focus} profile={profile} view="upcoming" />}
    <section aria-label="其他会话与定时任务" className="space-y-4 border-t pt-4" ref={otherTasks}>
      <h2 className="font-semibold">其他会话与定时任务</h2>
      <ActivityView />
    </section>
  </section>
}

export function LegacyTaskRoute({ tab }: { tab: string }) {
  const { search } = useLocation()
  const params = new URLSearchParams(search)

  if (tab === 'running' || tab === 'upcoming') {
    params.set('tab', 'queue')
    params.set('section', tab)
  } else {
    params.set('tab', tab)
  }

  return <Navigate replace to={`/cron?${params}`} />
}


export function LegacyPlan({ fallback }: { fallback: React.ReactNode }) {
  const contributions = useContributions(CRON_BLUEPRINTS_AREA)
  const [params] = useSearchParams()
  const target = contributions.map(entry => (entry.data as CronBlueprintContribution).planPath).find(Boolean)
  if (!target) return fallback
  const [path, query] = target.split('?')
  const next = new URLSearchParams(query)
  for (const key of ['business_id', 'topic_id']) {
    if (params.has(key)) next.set(key, params.get(key)!)
  }
  return <Navigate replace to={path + '?' + next} />
}

export function HistoryLinks() {
  const contributions = useContributions(CRON_BLUEPRINTS_AREA)
  const [, setParams] = useSearchParams()
  return contributions.flatMap(entry => (entry.data as CronBlueprintContribution).historyViews ?? []).map(view =>
    <Button key={view.id} onClick={() => setParams(previous => {
      const next = new URLSearchParams(previous)
      next.set('tab', 'history')
      next.set('historyView', view.id)
      return next
    })} size="sm" variant="link">{view.label}</Button>)
}

export function FilteredHistory({ id, clear }: { id: string; clear: () => void }) {
  const contributions = useContributions(CRON_BLUEPRINTS_AREA)
  const history = contributions.flatMap(entry => {
    const data = entry.data as CronBlueprintContribution
    return [data.history, ...(data.historyViews ?? [])]
  }).find(view => view?.id === id)

  return <div className="min-h-0 flex-1 overflow-auto">
    <Button onClick={clear} size="sm" variant="ghost">查看全部定时任务</Button>
    {history ? <ContribBoundary id={id}><ContribRender render={history.render} /></ContribBoundary>
      : <p role="status">当前筛选视图不可用。</p>}
  </div>
}
