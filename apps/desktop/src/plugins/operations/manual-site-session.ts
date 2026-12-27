import { host } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'

import type { LoginOwner } from './login-state'
import { $workspaces, ownerKey, scopeKey } from './workspace-state'

// A mounted carryover list needs only a refresh signal, never the choice or the receipt.
export const $draftReviewChange = atom<{ key: string } | null>(null)

export function reviewedDraft(owner: LoginOwner, site: string, home: string, expected?: string) {
  const active = manualTarget(owner, site, home)

  if (active && active.scope === expected) {
    $draftReviewChange.set({ key: scopeKey(owner, active.selected) })
  }
}

export function manualSession(owner: LoginOwner) {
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

export function manualTarget(owner: LoginOwner, site: string, home: string) {
  if (!/^manual-[a-f0-9]{32}$/.test(site)) {
    return
  }

  const active = manualSession(owner)
  const page = active?.pages?.find(p => p.id === site)

  if (!active || !page || page.needs_home_confirmation || page.url !== home || !home.startsWith('https://')) {
    return
  }

  return active
}
