import { atom } from 'nanostores'

import type { PluginChatDraft } from '@/store/plugin-chat-origin'

/** Registered by app wiring; the strip hides its new-chat action until the gateway UI is ready. */
export const $newSessionTabAction = atom<((draft?: PluginChatDraft) => void | Promise<void>) | null>(null)
