import { type CronBlueprintOwner, host } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'

import { $workspaceDirty, $workspaces, type OperationScope, ownerKey, scopePath } from './workspace-state'

export const UNVERIFIED_HISTORY_PATH = '/cron?tab=history&historyView=operations.unverified'

export function carryoverPath(day: string) {
  return UNVERIFIED_HISTORY_PATH + '&carryover=' + encodeURIComponent(day)
}

export const WORKSPACES_PATH = '/operations/workspaces'

export function recentRunsLink(scope?: OperationScope | null, record?: string) {
  const params = new URLSearchParams({ tab: 'recent' })

  if (record) { params.set('record', record) }

  const path = '/cron?' + params

  return scope ? scopePath(path, scope) : path
}

export function workspaceLink(view: 'plan' | 'history', scope?: OperationScope) {
  const path = view === 'plan' ? WORKSPACES_PATH + '?view=plan' : '/cron?tab=history&historyView=operations.ledger'

  return scope ? scopePath(path, scope) : path
}

export function currentWorkspaceLink(view: 'plan' | 'history', owner = host.state.requestOwner.get()) {
  return workspaceLink(view, $workspaces.get()[ownerKey(owner)]?.selected)
}

interface PendingLeave {
  key: string
  owner: string
  discardLabel: string
  proceed: () => void
}
export const $pendingLeave = atom<PendingLeave | null>(null)

export function dirtyScope(owner: CronBlueprintOwner) {
  return $workspaceDirty.get()[ownerKey(owner)]
}

export function guardWorkspaceChange(owner: CronBlueprintOwner, action: () => void, discardLabel = '放弃修改并切换') {
  if (ownerKey(owner) !== ownerKey(host.state.requestOwner.get())) {return}
  const key = dirtyScope(owner)

  if (key) {
    $pendingLeave.set({ key, owner: ownerKey(owner), discardLabel, proceed: action })
  } else {
    action()
  }
}

export function discardAndContinue() {
  const pending = $pendingLeave.get()
  $pendingLeave.set(null)
  const owner = host.state.requestOwner.get()

  if (!pending || pending.owner !== ownerKey(owner) || pending.key !== dirtyScope(owner)) {return}
  $workspaceDirty.set({ ...$workspaceDirty.get(), [pending.owner]: undefined })
  pending.proceed()
}
