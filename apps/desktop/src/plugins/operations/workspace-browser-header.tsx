import { Button, type CronBlueprintOwner, host, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'

import { $pendingLeave, guardWorkspaceChange } from './workspace-navigation'
import { $workspaces, type OperationScope, ownerKey, scopePath, showAccount, type WorkspaceCatalog } from './workspace-state'

interface Reference {
  scope: OperationScope
  epoch: number
}

export type WriteOwner = Reference & (
  { kind: 'publish' | 'comment'; action_id: string } |
  { kind: 'notification'; message_id: string }
)

const destinations = {
  publish: ['图文发布', '/content?tab=published'],
  comment: ['主动评论', '/interactions?tab=comment'],
  notification: ['通知处理', '/interactions?tab=messages']
} as const

function record(writer: WriteOwner) {
  return writer.kind === 'notification' ? writer.message_id : writer.action_id
}

export interface HeartbeatIssues {
  business_id: string
  epoch: number
  topics: { topic_id: string; reason: 'storage' | 'configuration' | 'busy' }[]
}

interface HeaderProps {
  scope: CronBlueprintOwner & { account_id?: string }
  issues?: HeartbeatIssues
  taskLabel: string
  writer?: WriteOwner
  windowKey?: string
}

export function currentWriter(previous: WriteOwner | undefined, next?: WriteOwner) {
  if (!next?.scope || !Object.hasOwn(destinations, next.kind) || !Number.isSafeInteger(next.epoch)) { return }
  const id = record(next)

  if (typeof id !== 'string' || !/^[a-f0-9]{64}$/.test(id)) { return }

  return previous && record(previous) === id && previous.epoch === next.epoch && previous.kind === next.kind &&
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

  const [label, destination] = destinations[writer.kind]

  function open() {
    const go = () => host.navigate(scopePath(destination + '&record=' + record(writer), writer.scope))
    deferred.current = go
    guardWorkspaceChange(scope, go)
  }

  return <div className="flex flex-wrap items-center gap-2">
    <span className="min-w-0 break-all">账号占用中 · {topic} · {label}</span>
    <Button onClick={open} size="sm" variant="outline">查看占用任务</Button>
  </div>
}

function heartbeatWarning(catalog: WorkspaceCatalog, account: string, issues?: HeartbeatIssues) {
  if (!issues || issues.epoch !== catalog.run_epoch || issues.business_id !== catalog.current_business_id) { return }
  const business = catalog.businesses.find(b => b.id === issues.business_id && b.account === account && !b.archived)

  if (!business) { return }
  const reasons = new Map(issues.topics.map(item => [item.topic_id, item.reason]))
  const topics = catalog.topics.filter(t => t.business_id === business.id && !t.archived && reasons.has(t.id))

  if (!topics.length) { return }
  const first = topics[0]
  const subject = topics.length === 1 ? `「${first.name}」` : `「${first.name}」等 ${topics.length} 个主题`
  const visible = new Set(topics.map(t => reasons.get(t.id)))
  const busy = visible.has('busy') ? '数据库正忙，' : ''
  const checks = [visible.has('storage') && '磁盘空间和目录权限', visible.has('configuration') && '主题设置'].filter(Boolean)

  return `${subject}暂时无法刷新，${busy}正在重试。${checks.length ? '请检查' + checks.join('、') + '。' : ''}`
}

export function AccountViewHeader({ scope, issues, taskLabel, writer, windowKey }: HeaderProps) {
  const state = useValue($workspaces)[ownerKey(scope)]
  const gateway = useValue(host.state.gateway)

  if (!scope.account_id || !state?.catalog) { return null }
  const topic = gateway === 'open' && windowKey && topicName(state.catalog, scope.account_id, writer)
  const warning = gateway === 'open' && heartbeatWarning(state.catalog, scope.account_id, issues)

  return <div className="space-y-1 border-b p-2 text-xs">
    <label>查看账号 <select aria-label="运营画面账号" className="rounded border bg-background p-1" onChange={e => showAccount(scope, e.target.value)} value={scope.account_id}>
      {state.catalog.accounts.filter(a => state.catalog!.businesses.some(b => !b.archived && b.account === a.id)).map(a => <option key={a.id} value={a.id}>{state.catalog!.businesses.filter(b => b.account === a.id).map(b => b.name).join('、')} · {a.identity || '待登录'}</option>)}
    </select></label>
    {topic && writer && <OccupyingAction key={JSON.stringify([windowKey, writer.epoch, writer.scope.topic_id, writer.kind, record(writer)])}
      scope={scope} topic={topic} writer={writer} />}
    {!topic && taskLabel && <p>最近执行主题：{taskLabel}</p>}
    {warning && <p className="break-all text-destructive" role="status">{warning}</p>}
  </div>
}
