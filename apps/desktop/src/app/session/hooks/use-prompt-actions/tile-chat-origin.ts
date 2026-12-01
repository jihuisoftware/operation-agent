import { prepareChatText } from '@/store/plugin-chat-origin'
import { $sessionTiles, patchSessionTile, type SessionTile } from '@/store/session-states'

import { removePreparedSubmission } from './prepared-submissions'

export async function retireAcceptedSubmission(key: string, id: string, tile?: SessionTile) {
  await removePreparedSubmission(key, id).catch(error => console.warn('[prepared-submission-retire]', error))

  if (tile?.chatOrigin && $sessionTiles.get().some(t => t.storedSessionId === tile.storedSessionId && t.chatOrigin === tile.chatOrigin)) {
    patchSessionTile(tile.storedSessionId, { chatOrigin: undefined })
  }
}

export function prepareTileText(tile: SessionTile | undefined, text: string, submissionId: string) {
  return tile?.chatOrigin
    ? prepareChatText(text, tile.storedSessionId, submissionId, tile.chatOrigin, tile.ownerRoute)
    : text
}
