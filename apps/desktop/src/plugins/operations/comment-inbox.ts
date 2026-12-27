import { host } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'
import { useEffect, useState } from 'react'

import type { LoginOwner } from './login-state'
import { manualSession, manualTarget } from './manual-site-session'
import type { Channel } from './web-automation/notification-regions'
import { scopePath } from './workspace-state'

// Only the mounted inbox needs invalidating. Never put comment text or a review in a shared store.
const arrivals = atom<{ scope: string; site: string } | null>(null)

export interface CommentReference {
  check_reply?:boolean
  match: string
  channel: Channel
  reviewed: boolean
}

export interface CommentTarget extends CommentReference {
  message: string
}

export interface CommentInbox {
  key: string
  received: () => void
  open: (record?: string) => boolean
}

export function commentInbox(owner: LoginOwner, site: string, home: string): CommentInbox | undefined {
  const active = manualTarget(owner, site, home)

  if (!active) {
    return
  }

  const { scope, selected } = active

  return {
    key: scope,
    received: () => arrivals.set({ scope, site }),
    open(record) {
      if (manualTarget(owner, site, home)?.scope !== scope) {
        return false
      }

      const entry = record ? '&record=' + encodeURIComponent(record) : ''
      host.navigate(scopePath('/interactions?tab=messages&platform=' + site + '&source=reply' + entry, selected))

      return true
    }
  }
}

export function useCommentRevision(owner: LoginOwner | undefined, platform: string, source: string) {
  const [revision, setRevision] = useState(0)
  const scope = owner && manualSession(owner)?.scope

  useEffect(() => {
    if (!scope || (source && source !== 'reply')) {
      return
    }

    return arrivals.listen(event => {
      if (event?.scope === scope && (!platform || platform === event.site)) {
        setRevision(n => n + 1)
      }
    })
  }, [scope, platform, source])

  return revision
}
