import { host } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'
import { useEffect, useState } from 'react'

import type { LoginOwner } from './login-state'
import type { Channel } from './web-automation/notification-regions'
import { $workspaces, ownerKey, scopeKey, scopePath } from './workspace-state'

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

function session(owner: LoginOwner) {
  if (ownerKey(host.state.requestOwner.get()) !== ownerKey(owner)) {
    return
  }

  const { selected, catalog } = $workspaces.get()[ownerKey(owner)] ?? {}
  const business = catalog?.businesses.find(b => b.id === selected?.business_id)

  if (
    !selected ||
    !catalog ||
    !business ||
    business.archived ||
    business.paused ||
    business.account !== owner.account_id ||
    catalog.current_business_id !== selected.business_id ||
    !Number.isSafeInteger(catalog.run_epoch)
  ) {
    return
  }

  const topic = catalog.topics?.find(t => t.id === selected.topic_id && t.business_id === selected.business_id)

  if (!topic || topic.archived) {
    return
  }

  const scope = JSON.stringify([scopeKey(owner, selected), business.account, catalog.run_epoch])

  return { scope, selected, pages: catalog.accounts.find(a => a.id === owner.account_id)?.manual_platforms }
}

function target(owner: LoginOwner, site: string, home: string) {
  if (!/^manual-[a-f0-9]{32}$/.test(site)) {
    return
  }

  const active = session(owner)
  const page = active?.pages?.find(p => p.id === site)

  if (!active || !page || page.needs_home_confirmation || page.url !== home || !home.startsWith('https://')) {
    return
  }

  return active
}

export function commentInbox(owner: LoginOwner, site: string, home: string): CommentInbox | undefined {
  const active = target(owner, site, home)

  if (!active) {
    return
  }

  const { scope, selected } = active

  return {
    key: scope,
    received: () => arrivals.set({ scope, site }),
    open(record) {
      if (target(owner, site, home)?.scope !== scope) {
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
  const scope = owner && session(owner)?.scope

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
