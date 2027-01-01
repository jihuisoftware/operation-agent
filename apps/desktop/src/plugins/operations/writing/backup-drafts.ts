import { firstCopy, type Recovery, visitBusinessCopies } from './journal'
import { pendingEditors } from './workspace'

export interface BackupDraft {
  id: string
  topic: string
  title: string
  first: boolean
  pending: boolean
  copies: number
  canOpen: boolean
}

export interface DraftCheck {
  drafts: BackupDraft[]
  unavailable: boolean
}

function unsynced(value: Recovery) {
  return value.draft.revision ? value.dirty || Boolean(value.pending) : firstCopy(value)
}

export async function checkBackupDrafts(owner: string, business: string): Promise<DraftCheck> {
  const scopePrefix = JSON.stringify([owner, business]).slice(0, -1) + ','
  const keyPrefix = JSON.stringify([scopePrefix]).slice(0, -2)
  const drafts = new Map<string, BackupDraft>()
  const ownKeys = new Set<string>()
  const ownChanges = new Set<string>()
  let unavailable = false

  function collect(key: string, value: Recovery, own: boolean) {
    if (!key.startsWith(keyPrefix)) {return}

    const [scope, id] = JSON.parse(key)
    const [entryOwner, businessId, topic] = JSON.parse(scope)

    if (entryOwner !== owner || businessId !== business) {return}

    if (typeof topic !== 'string' || !topic || typeof id !== 'string' || !id ||
      value.draft.id !== id || typeof value.draft.title !== 'string') {
      unavailable = true

      return
    }

    if (own) {ownKeys.add(key)}

    if (!unsynced(value)) {return}

    const previous = drafts.get(key)
    const copies = (previous?.copies ?? 0) + (own && ownChanges.has(key) ? 0 : 1)

    if (own) {ownChanges.add(key)}
    drafts.set(key, {
      id, topic, copies, first: !value.draft.revision,
      title: value.draft.title || '未命名草稿',
      pending: Boolean(value.pending || previous?.pending),
      canOpen: copies === 1
    })
  }

  try {
    await visitBusinessCopies(scopePrefix, collect)
  } catch {
    unavailable = true
  }

  // A just-detached writer can still be checkpointing or unable to write to disk.
  for (const [key, state] of pendingEditors(keyPrefix)) {collect(key, state, true)}

  for (const [key, draft] of drafts) {
    // The editor prioritizes this window's saved copy over a different window's edits.
    if (ownKeys.has(key) && !ownChanges.has(key)) {draft.canOpen = false}
  }

  return { drafts: [...drafts.values()], unavailable }
}
