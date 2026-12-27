import type { outlineRegion } from './field-outline'
import type { CommentRows } from './notification-list'
import { type ReadReply, replySource } from './notification-self-reply'
import { digest } from './surface'

export interface RowCheck {
  operation: 'single'
  challenge: string
  selector: string
  expires: number
  marker?: string
  proof?: string
  replyChallenge?: string
}

interface Entry {
  id: string
  field: HTMLElement
}
type Login = { actor: string } | null

// This function executes inside the guest. Only the target's text is read,
// after the identifier lookup and a new login, document and layout check.
async function matchRow(
  hash: typeof digest,
  reply: ReadReply | null,
  request: RowCheck,
  entries: Entry[],
  verify: () => Promise<Login>,
  fresh: (login: Login) => Entry[] | undefined,
  read: (entries: Entry[]) => CommentRows | null,
  outline: typeof outlineRegion
) {
  const keys = await Promise.all(
    entries.map(async entry => {
      const key = await hash(entry.id)

      return { id: entry.id, key, selector: await hash([request.challenge, key]) }
    })
  )

  const matches = keys.filter(key => key.selector === request.selector)

  if (matches.length !== 1) {
    return null
  }

  const target = matches[0]

  function observe(login: Login) {
    const entry = fresh(login)?.find(item => item.id === target.id)

    if (!entry || Date.now() >= request.expires || !outline(null, [entry.field], '', 'check')) {
      return null
    }

    const text = read([entry])?.[0][1]

    return text ? { field: entry.field, text } : null
  }

  const original = observe(await verify())

  if (!original) {
    return null
  }

  const proof = await hash([request.challenge, target.key, original.text])

  if (!request.marker && !reply) {
    return { proof }
  }

  if (proof !== request.proof) {
    return null
  }

  // Hashing is asynchronous. A page can replace or move the comment in between.
  const current = observe(await verify())

  if (!current || current.text !== original.text) {
    return null
  }

  if (reply) {
    return reply(current, target.id, target.key, async () => observe(await verify()))
  }

  return request.marker ? { marked: outline(null, [current.field], request.marker, 'comment') } : null
}

export type Matcher = (
  request: RowCheck,
  entries: Entry[],
  verify: () => Promise<Login>,
  fresh: (login: Login) => Entry[] | undefined,
  read: (entries: Entry[]) => CommentRows | null,
  outline: typeof outlineRegion
) => ReturnType<typeof matchRow>

export function matchingSource(request: RowCheck, actor: string) {
  const reader = request.replyChallenge ? replySource(request.replyChallenge, actor, request.expires) : 'null'

  return '(' + matchRow.toString() + ').bind(null,' + digest.toString() + ',' + reader + ')'
}
