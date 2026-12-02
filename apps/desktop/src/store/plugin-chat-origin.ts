import { pluginRest } from '@/api/plugins'
import type { PluginProfileRoute } from '@/sdk/profile-request'

import type { SessionOwnerRoute } from './session-request-router'

/** A serializable first-message source belonging to a single draft tile. */
export interface PluginChatOrigin {
  label: string
  pluginId: string
  preparePath: string
}

export function isPluginChatOrigin(value: unknown): value is PluginChatOrigin {
  if (!value || typeof value !== 'object') {return false}
  const fields = value as Partial<PluginChatOrigin>

  return typeof fields.label === 'string' && typeof fields.pluginId === 'string' &&
    /^[a-z0-9][a-z0-9_-]*$/.test(fields.pluginId) &&
    typeof fields.preparePath === 'string' && fields.preparePath.startsWith('/')
}

export async function prepareChatText(text: string, sessionId: string, submissionId: string,
  origin: PluginChatOrigin, route: SessionOwnerRoute | undefined) {
  if (!route || !isPluginChatOrigin(origin)) {throw new Error('无法确认此对话的来源，请重新打开主题对话。')}

  const result = await pluginRest<{ context: string | null }>(origin.pluginId, origin.preparePath, {
    owner: { connectionId: route.connectionId, profile: route.profile },
    method: 'POST', body: { session_id: sessionId, submission_id: submissionId }
  })

  return result.context ? `${text}\n\n【对话背景 · ${origin.label}】\n${result.context}` : text
}

export interface PluginChatDraft {
  toolsets?: string[]
  cwd?: string
  origin: PluginChatOrigin
  route: PluginProfileRoute
  requestId: string
}
