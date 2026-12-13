import { useStore } from '@nanostores/react'
import { $sessionTiles } from '@/store/session-states'
import { $apiRequestScope } from '@/api/client'
import { useComposerScope } from '@/app/chat/composer/scope'
import { useSessionView } from '@/app/chat/session-view'

/** Owner of this composer, including a background split tile. */
export function useChatSurface() {
  const view = useSessionView()
  const composer = useComposerScope()
  const active = useStore($apiRequestScope)
  const storedId = useStore(view.$storedId)
  const tiles = useStore($sessionTiles)
  const connectionId = composer.connectionId ?? active.connectionId
  const profile = composer.profile ?? active.profile
  const tile = tiles.find(
    t =>
      t.storedSessionId === storedId &&
      t.ownerRoute?.connectionId === connectionId &&
      (t.ownerRoute?.targetProfile ?? t.ownerRoute?.profile) === profile
  )
  return {
    storedId,
    origin: tile?.chatOrigin,
    busy: useStore(view.$busy),
    connectionId,
    profile
  }
}
