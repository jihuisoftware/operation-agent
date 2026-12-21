import { type CronBlueprintOwner, type PluginContext } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'

import type { AssistantProfile } from './business-chat'
import { displayShortcut } from './shortcut-privacy'
import type { Policy } from './types'

export interface OperationScope { business_id: string; topic_id: string }
export interface WorkspaceBusiness { assistant?: AssistantProfile; folder?: string | null; project_id?: string | null; id: string; name: string; category: string; archived: number; paused: number; account: string; transfer_checks?: { pending: number; total: number } }
export interface WorkspaceTopic { id: string; business_id: string; name: string; archived: number }
export interface ManualPlatform { id: string; name: string; url: string; needs_home_confirmation?: boolean }
export interface WorkspaceAccount { id: string; identity: string; conflict: string; held: number; manual_platforms?: ManualPlatform[] }
type PullPlatforms = NonNullable<Policy['notification_platforms']>
export interface WorkspaceCatalog { pull_platforms?: PullPlatforms | null; run_epoch?: number; last_stop?: {name:string; unscheduled:number; cancelled:number; unresolved:number} | null; current_business_id?: string | null; businesses: WorkspaceBusiness[]; topics: WorkspaceTopic[]; accounts: WorkspaceAccount[]; selection?: OperationScope | null }
export interface WorkspaceState { catalog?: WorkspaceCatalog; selected?: OperationScope; error?: string }
export const $workspaces = atom<Record<string, WorkspaceState>>({})
// The foreground editor can belong to a topic other than the sidebar selection.
export const $workspaceDirty = atom<Record<string, string | undefined>>({})
export const $workspaceBrowser = atom<Record<string, { business_id: string; account_id: string }>>({})

export function showAccount(owner: CronBlueprintOwner, account: string) {
  const key = ownerKey(owner)
  const business = $workspaces.get()[key]?.selected?.business_id

  if (business) { $workspaceBrowser.set({ ...$workspaceBrowser.get(), [key]: { business_id: business, account_id: account } }) }
}

export function ownerKey(owner: CronBlueprintOwner) { return JSON.stringify([owner.connectionId, owner.profile || 'default']) }

export function scopeKey(owner: CronBlueprintOwner, scope: OperationScope) { return JSON.stringify([ownerKey(owner), scope.business_id, scope.topic_id]) }

type CatalogEdit = (catalog: WorkspaceCatalog) => WorkspaceCatalog
interface CatalogRead {
  request: Promise<WorkspaceCatalog | undefined>
  edits: CatalogEdit[]
}
const loading = new Map<string, CatalogRead>()

function confirmedEdit(owner: CronBlueprintOwner, edit: CatalogEdit) {
  const key = ownerKey(owner)
  const state = $workspaces.get()[key]

  // An older read can still bring new accounts and status. Replay only the
  // fields we saved during that read, without making the editor wait for it.
  loading.get(key)?.edits.push(edit)

  if (!state?.catalog) {return}
  $workspaces.set({ ...$workspaces.get(), [key]: { ...state, catalog: edit(state.catalog) } })
}

export function updateTopicName(owner: CronBlueprintOwner, scope: OperationScope, name: string) {
  confirmedEdit(owner, catalog => ({
    ...catalog,
    topics: catalog.topics.map(t => t.id === scope.topic_id && t.business_id === scope.business_id ? { ...t, name } : t)
  }))
}

export function scopePath(path: string, scope: OperationScope) {
  const [pathname, query = ''] = path.split('?')
  const params = new URLSearchParams(query)
  params.set('business_id', scope.business_id)
  params.set('topic_id', scope.topic_id)

  return `${pathname}?${params}`
}

export function scopedContext(ctx: PluginContext, owner: CronBlueprintOwner, scope?: OperationScope): PluginContext {
  return { ...ctx, rest: (path, options) => ctx.rest(scope ? scopePath(path, scope) : path, { ...options, owner }) }
}

const routeWriters = new Map<string, (scope: OperationScope) => void>()

export function bindScopeRoute(owner: CronBlueprintOwner, write: (scope: OperationScope) => void) {
  const key = ownerKey(owner)
  routeWriters.set(key, write)

  return () => { if (routeWriters.get(key) === write) { routeWriters.delete(key) } }
}

export function chooseScope(owner: CronBlueprintOwner, selected: OperationScope, updateRoute = true) {
  const key = ownerKey(owner)
  $workspaces.set({ ...$workspaces.get(), [key]: { ...$workspaces.get()[key], selected } })

  if (updateRoute) { routeWriters.get(key)?.(selected) }
  void selectionWriters.get(key)?.(selected).catch(error => {
    $workspaces.set({ ...$workspaces.get(), [key]: { ...$workspaces.get()[key], error: `切换已完成，但记忆选择失败：${String(error)}` } })
  })
}

export async function savePullPlatforms(ctx: PluginContext, owner: CronBlueprintOwner, platforms: PullPlatforms) {
  const result = await ctx.rest<{ pull_platforms: PullPlatforms }>('/workspaces/pull-platforms', {
    owner, method: 'PUT', body: { platforms }
  })

  confirmedEdit(owner, catalog => ({ ...catalog, pull_platforms: result.pull_platforms }))
}

export function updateManualPlatforms(owner: CronBlueprintOwner, accountId: string, pages: ManualPlatform[]) {
  const shortcuts = pages.map(displayShortcut)
  confirmedEdit(owner, catalog => ({
    ...catalog,
    accounts: catalog.accounts.map(account =>
      account.id === accountId ? { ...account, manual_platforms: shortcuts } : account
    )
  }))
}

const selectionWriters = new Map<string, (scope: OperationScope) => Promise<unknown>>()

export async function loadWorkspaces(ctx: PluginContext, owner: CronBlueprintOwner) {
  const key = ownerKey(owner)
  selectionWriters.set(key, scope => ctx.rest('/workspaces/selection', { owner, method: 'PUT', body: scope }))
  await (loading.get(key)?.request ?? reloadWorkspaces(ctx, owner))
}

// A receipt check needs a read that began after the write, never a previous poll.
export function reloadWorkspaces(ctx: PluginContext, owner: CronBlueprintOwner) {
  const key = ownerKey(owner)
  const edits: CatalogEdit[] = []
  const currentRead = () => loading.get(key)?.edits === edits

  const request = ctx.rest<WorkspaceCatalog>('/workspaces', { owner }).then(raw => {
    if (!currentRead()) { return }

    const accounts = raw.accounts.map(account => account.manual_platforms
      ? { ...account, manual_platforms: account.manual_platforms.map(displayShortcut) } : account)

    const catalog = edits.reduce((value, edit) => edit(value), { ...raw, accounts })
    const current = $workspaces.get()[key]?.selected

    const topic = catalog.topics.find(t => t.id === current?.topic_id && t.business_id === current.business_id)
      || catalog.topics.find(t => t.id === catalog.selection?.topic_id && t.business_id === catalog.selection.business_id && (!catalog.current_business_id || t.business_id === catalog.current_business_id) && !t.archived)
      || catalog.topics.find(t => t.business_id === catalog.current_business_id && !t.archived)
      || (!catalog.current_business_id ? catalog.topics[0] : undefined)

    const selected = topic && current?.topic_id === topic.id && current.business_id === topic.business_id ? current : topic ? { business_id: topic.business_id, topic_id: topic.id } : undefined
    $workspaces.set({ ...$workspaces.get(), [key]: { catalog, selected } })

    return catalog
  }).catch(error => {
    if (currentRead()) {
      $workspaces.set({ ...$workspaces.get(), [key]: { ...$workspaces.get()[key], error: String(error) } })
    }

    return undefined
  }).finally(() => { if (currentRead()) { loading.delete(key) } })

  loading.set(key, { request, edits })

  return request
}
