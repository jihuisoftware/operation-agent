import { $sessionTiles, focusOpenSession } from '@/store/session-states'
import type { PluginChatOrigin } from '@/store/plugin-chat-origin'
import type { PluginProfileRoute } from './profile-request'

/** Unsent drafts have no durable first-message binding to look up yet. */
export function focusOpenOrigin(origin: PluginChatOrigin, route: PluginProfileRoute) {
  const existing = $sessionTiles
    .get()
    .find(
      tile =>
        !tile.error &&
        tile.chatOrigin?.pluginId === origin.pluginId &&
        tile.chatOrigin.preparePath === origin.preparePath &&
        tile.ownerRoute?.connectionId === route.connectionId &&
        tile.ownerRoute.profile === route.profile &&
        tile.ownerRoute.targetProfile === route.targetProfile &&
        tile.ownerRoute.mode === route.mode
    )
  return existing !== undefined && focusOpenSession(existing.storedSessionId) === 'tile'
}
