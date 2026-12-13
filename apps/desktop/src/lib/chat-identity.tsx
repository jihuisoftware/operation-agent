import { useAuiState } from '@assistant-ui/react'
import { createContext, type ReactNode, useCallback, useContext, useLayoutEffect, useState } from 'react'

export interface ChatIdentity {
  header: ReactNode
  welcome: ReactNode
  avatar: ReactNode
  name: string
}
interface Entry {
  scope: string
  value: ChatIdentity
}
const Publish = createContext<((value: ChatIdentity) => () => void) | null>(null)
export const ChatIdentityContext = createContext<ChatIdentity | null>(null)

/** One presentation per mounted runtime. Never look up an assistant from the focused sidebar. */
export function ChatIdentityFrame({ scope, children }: { scope: string; children: ReactNode }) {
  const [entry, set] = useState<Entry>()
  const publish = useCallback(
    (value: ChatIdentity) => {
      const next = { scope, value }
      set(next)
      return () => set(current => (current === next ? undefined : current))
    },
    [scope]
  )
  const identity = entry?.scope === scope ? entry.value : null
  return (
    <Publish.Provider value={publish}>
      <ChatIdentityContext.Provider value={identity}>
        {identity && <Header identity={identity} />}
        {children}
      </ChatIdentityContext.Provider>
    </Publish.Provider>
  )
}

function Header({ identity }: { identity: ChatIdentity }) {
  const empty = useAuiState(s => s.thread.messages.length === 0)
  return empty ? null : identity.header
}

export function useChatIdentity(identity: ChatIdentity | null) {
  const publish = useContext(Publish)
  useLayoutEffect(() => (identity ? publish?.(identity) : undefined), [publish, identity])
}
