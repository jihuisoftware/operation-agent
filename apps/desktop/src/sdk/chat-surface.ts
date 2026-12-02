import { useStore } from '@nanostores/react'
import { $apiRequestScope } from '@/api/client'
import { useComposerScope } from '@/app/chat/composer/scope'
import { useSessionView } from '@/app/chat/session-view'

/** Owner of this composer, including a background split tile. */
export function useChatSurface() {
  const view = useSessionView()
  const composer = useComposerScope()
  const active = useStore($apiRequestScope)
  return {
    storedId: useStore(view.$storedId),
    busy: useStore(view.$busy),
    connectionId: composer.connectionId ?? active.connectionId,
    profile: composer.profile ?? active.profile
  }
}
