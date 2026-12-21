import { Button, type CronBlueprintOwner, host, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'

import { $pendingLeave, guardWorkspaceChange } from './workspace-navigation'
import { $workspaces, type OperationScope, ownerKey, scopePath, showAccount, type WorkspaceCatalog } from './workspace-state'

export interface WriteOwner {
  scope: OperationScope
  action_id: string
  kind: 'publish' | 'comment'
  epoch: number
}

interface HeaderProps {
  scope: CronBlueprintOwner & { account_id?: string }
  taskLabel: string
  writer?: WriteOwner
  windowKey?: string
}

export function currentWriter(previous: WriteOwner | undefined, next?: WriteOwner) {
  if (!next?.scope || typeof next.action_id !== 'string' || !/^[a-f0-9]{64}$/.test(next.action_id) ||
    !['publish', 'comment'].includes(next.kind) || !Number.isSafeInteger(next.epoch)) { return }

  return previous?.action_id === next.action_id && previous.epoch === next.epoch && previous.kind === next.kind &&
    previous.scope.business_id === next.scope.business_id && previous.scope.topic_id === next.scope.topic_id ? previous : next
}

function topicName(catalog: WorkspaceCatalog, account: string, writer?: WriteOwner) {
  if (!writer || writer.epoch !== catalog.run_epoch || writer.scope.business_id !== catalog.current_business_id) { return }

  const current = catalog.businesses.find(b => b.id === writer.scope.business_id)

  if (!current || current.archived || current.paused || current.account !== account) { return }

  return catalog.topics.find(t => t.id === writer.scope.topic_id && t.business_id === current.id && !t.archived)?.name
}

function OccupyingAction({ scope, writer, topic }: { scope: CronBlueprintOwner; writer: WriteOwner; topic: string }) {
  const deferred = useRef<(() => void) | undefined>(undefined)

  // Dismiss only the prompt created by this link if a later heartbeat
  // releases the lease while the user is deciding about an unsaved draft.
  useEffect(() => () => {
    if (deferred.current && $pendingLeave.get()?.proceed === deferred.current) { $pendingLeave.set(null) }
  }, [])

  const publish = writer.kind === 'publish'

  function open() {
    const destination = publish ? '/content?tab=published' : '/interactions?tab=comment'
    const go = () => host.navigate(scopePath(destination + '&record=' + writer.action_id, writer.scope))
    deferred.current = go
    guardWorkspaceChange(scope, go)
  }

  return <div className="flex flex-wrap items-center gap-2">
    <span className="min-w-0 break-all">账号占用中 · {topic} · {publish ? '图文发布' : '主动评论'}</span>
    <Button onClick={open} size="sm" variant="outline">查看占用任务</Button>
  </div>
}

export function AccountViewHeader({ scope, taskLabel, writer, windowKey }: HeaderProps) {
  const state = useValue($workspaces)[ownerKey(scope)]
  const gateway = useValue(host.state.gateway)

  if (!scope.account_id || !state?.catalog) { return null }
  const topic = gateway === 'open' && windowKey && topicName(state.catalog, scope.account_id, writer)

  return <div className="space-y-1 border-b p-2 text-xs">
    <label>查看账号 <select aria-label="运营画面账号" className="rounded border bg-background p-1" onChange={e => showAccount(scope, e.target.value)} value={scope.account_id}>
      {state.catalog.accounts.filter(a => state.catalog!.businesses.some(b => !b.archived && b.account === a.id)).map(a => <option key={a.id} value={a.id}>{state.catalog!.businesses.filter(b => b.account === a.id).map(b => b.name).join('、')} · {a.identity || '待登录'}</option>)}
    </select></label>
    {topic && writer && <OccupyingAction key={JSON.stringify([windowKey, writer.epoch, writer.scope.topic_id, writer.action_id])}
      scope={scope} topic={topic} writer={writer} />}
    {!topic && taskLabel && <p>最近执行主题：{taskLabel}</p>}
  </div>
}
