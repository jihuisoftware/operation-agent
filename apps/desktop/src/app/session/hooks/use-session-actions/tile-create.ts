import { notifyError } from '@/store/notifications'
import type { AgentProfileRoute } from '@/store/profile'
import type { SessionTileWorkspaceScope } from '@/store/session-states'

export interface TileCreateOptions {
  toolsets?: string[]
  anchor?: string
  before?: null | string
  cwd?: null | string
  listed?: boolean
  profile?: string
  route?: AgentProfileRoute | null
  requestId?: string
  workspaceScope?: SessionTileWorkspaceScope
}

export function tileCreateFields(options?: TileCreateOptions) {
  return { ...options?.toolsets && {toolsets:options.toolsets}, request_id:tileRequestId(options) }
}

function tileRequestId(options?: TileCreateOptions) {
  return options?.requestId ?? crypto.randomUUID()
}

export function reportTileError(options: TileCreateOptions | undefined, error: unknown, message: string) {
  if (options?.workspaceScope?.chatOrigin) {throw error}
  notifyError(error, message)
}
