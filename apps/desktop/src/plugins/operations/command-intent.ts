import type { BrowserCommand } from './types'

interface Intent {
  name: string
  maySubmit: boolean
}

const inventories = new Map([
  ['notifications', 'notifications.read'],
  ['site_notifications', 'notifications.read'],
  ['zhihu_notifications', 'notifications.read'],
  ['weibo_notifications', 'notifications.read'],
  ['xiaohongshu_peers', 'content.collect'],
  ['xiaohongshu_collection', 'content.collect'],
  ['xiaohongshu_metrics', 'publication.metrics'],
  ['comment', 'comment.candidates']
])

const inbox = new Map([
  ['comment', 'comment.candidates'],
  ['reply', 'notifications.read'],
  ['reaction', 'notifications.read'],
  ['follow', 'notifications.read'],
  ['dm', 'direct_messages.read']
])

const interactions = new Map([
  ['comment', 'comment.create'],
  ['reply', 'reply.create'],
  ['follow', 'account.follow'],
  ['dm', 'direct_messages.send']
])

function intent(name: string | undefined, maySubmit = false): Intent | null {
  return name ? { name, maySubmit } : null
}

function reviewIntent(payload: Record<string, unknown>) {
  if (typeof payload.verify_only !== 'boolean' || (payload.source !== 'reply' && payload.source !== 'follow')) {
    return null
  }

  return payload.verify_only ? intent('message.verify') : intent('message.apply', true)
}

function submissionIntent(kind: string, subtype: string | null | undefined) {
  if (kind === 'publish' && (subtype == null || subtype === 'publish')) { return intent('publish.post', true) }

  return kind === 'interact' ? intent(interactions.get(subtype ?? ''), true) : null
}

// Infer from the actual operation even when a newer server sends a label.
// The label is a compatibility check, never a grant.
export function commandIntent(kind: string, payload: Record<string, unknown>): Intent | null {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) { return null }
  const subtype = payload.kind
  const inventory = payload.readonly_inventory

  if (subtype != null && typeof subtype !== 'string') { return null }

  if (inventory != null && (kind !== 'account' || typeof inventory !== 'string')) { return null }

  if (payload.wake_probe) {
    return kind === 'account' && inventory == null ? intent('account.revalidate') : null
  }

  switch (kind) {
    case 'account': return intent(inventory == null ? 'account.check' : inventories.get(inventory))

    case 'inbox': return intent(inbox.get(subtype ?? ''))

    case 'verify': return intent('action.verify')

    case 'message_review': return reviewIntent(payload)

    default: return 'verify_only' in payload ? null : submissionIntent(kind, subtype)
  }
}

export function resolveCommandIntent(command: BrowserCommand): Intent | null {
  const actual = commandIntent(command.kind, command.payload)

  return command.intent === undefined || actual?.name === command.intent ? actual : null
}
