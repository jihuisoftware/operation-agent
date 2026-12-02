import { host, type PluginContext } from '@hermes/plugin-sdk'
import { loadWorkspaces, ownerKey } from './workspace-state'

export function registerAssistantRefresh(ctx: PluginContext) {
  const channel = new BroadcastChannel('operations-assistant-changes')
  const refresh = (key: string) => {
    const owner = host.state.requestOwner.get()
    if (ownerKey(owner) !== key) return
    void loadWorkspaces(ctx, owner)
    window.dispatchEvent(new CustomEvent('operations-settings-updated', { detail: key }))
  }
  channel.onmessage = event => refresh(event.data)
  ctx.onDispose(() => channel.close())
  ctx.onEvent('tool.complete', event => {
    const name = (event.payload as { name?: string })?.name
    if (
      !name ||
      !['operations_configure', 'operations_control', 'operations_revise', 'operations_workflow'].includes(name)
    )
      return
    const owner = host.state.requestOwner.get()
    if (!event.connectionId && owner.connectionId && owner.connectionId !== 'local') return
    const key = ownerKey({
      connectionId: event.connectionId ?? owner.connectionId,
      profile: event.profile ?? owner.profile
    })
    channel.postMessage(key)
    refresh(key)
  })
}
