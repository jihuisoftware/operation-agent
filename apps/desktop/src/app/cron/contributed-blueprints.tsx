import { useStore } from '@nanostores/react'
import { useNavigate } from 'react-router'
import { useCallback, useMemo } from 'react'

import { $apiRequestScope, resolveOwnerNow } from '@/api/client'
import { ensureGatewayForAgent } from '@/store/gateway'
import { notifyError } from '@/store/notifications'
import { navigateToWorkspacePage } from '../routes'
import { Button } from '@/components/ui/button'
import { ContribBoundary, ContribRender } from '@/contrib/react/boundary'
import { useContributions } from '@/contrib/react/use-contributions'
import { CRON_BLUEPRINTS_AREA, type CronBlueprintContribution, type CronBlueprintOwner } from '@/sdk/cron'

export function ContributedBlueprints({
  profile,
  view,
  focus
}: {
  profile: string
  focus?: 'running' | 'upcoming'
  view: 'blueprints' | 'summary' | 'upcoming'
}) {
  const scope = useStore($apiRequestScope)
  const owner = useMemo(() => ({ connectionId: scope.connectionId, profile }), [scope.connectionId, profile])
  const contributions = useContributions(CRON_BLUEPRINTS_AREA)

  if (!contributions.length) {
    return view === 'summary' ? null : (
      <div className="space-y-3 p-6 text-sm">
        <p>运营蓝图插件尚未启用或加载失败。</p>
        <p className="text-muted-foreground">请在功能与插件中启用运营插件；更新后重启 Desktop 和 Server。</p>
        <Button
          onClick={() => {
            window.location.hash = '/settings?tab=plugins'
          }}
          variant="outline"
        >
          管理插件
        </Button>
      </div>
    )
  }

  return (
    <>
      {contributions.map(entry => (
        <ContributionEntry
          data={entry.data as CronBlueprintContribution}
          focus={focus}
          id={entry.id}
          key={`${entry.id}:${JSON.stringify(owner)}:${view}`}
          owner={owner}
          view={view}
        />
      ))}
    </>
  )
}

function ContributionEntry({
  id,
  data,
  owner,
  view,
  focus
}: {
  id: string
  data: CronBlueprintContribution
  focus?: 'running' | 'upcoming'
  owner: { connectionId: string | null; profile: string }
  view: 'blueprints' | 'summary' | 'upcoming'
}) {
  const render = useCallback(
    () => (view === 'upcoming' ? data.renderUpcoming?.({ owner, focus }) : data.render?.({ owner, view })),
    [data, owner, view, focus]
  )

  return (
    <ContribBoundary id={id}>
      <ContribRender render={render} />
    </ContribBoundary>
  )
}

export function ExecutionLinks({ owner, context }: { owner: CronBlueprintOwner; context: Record<string, unknown> }) {
  return useContributions(CRON_BLUEPRINTS_AREA).map(entry => {
    const render = (entry.data as CronBlueprintContribution).renderExecution
    return render && <ContribBoundary id={entry.id} key={entry.id}><ContribRender render={() => render({ owner, context })} /></ContribBoundary>
  })
}

export function ManagedJobLink({ managedBy, profile }: { managedBy: string; profile?: string }) {
  const navigate = useNavigate()
  const scope = useStore($apiRequestScope)
  const link = useContributions(CRON_BLUEPRINTS_AREA)
    .map(entry => (entry.data as CronBlueprintContribution).managedJobLink)
    .find(item => item?.managedBy === managedBy)
  if (!link) return null

  const open = async () => {
    const owner = resolveOwnerNow(scope)
    if (profile && profile !== (owner.profile || 'default')) {
      const active = await ensureGatewayForAgent(owner.connectionId, profile)
      if (!active) return
    }
    navigateToWorkspacePage(navigate, link.path)
  }
  return <Button onClick={() => void open().catch(reason => notifyError(reason, '无法打开任务所属工作区'))} size="sm" variant="link">{link.label}</Button>
}
