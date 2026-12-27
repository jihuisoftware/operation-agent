import { type OwnByline, ownBylineSource } from '../article-byline'
import { sensitiveLessonText } from '../lesson-privacy'

import { outlineRegion } from './field-outline'
import { visible } from './lesson-account'
import { digest } from './surface'

export interface ReplyDigest {
  author: string
  identity: string
  posted: string
  words: string
}

interface Original {
  field: HTMLElement
  text: string
}

export type ReadReply = (
  original: Original,
  id: string,
  key: string,
  again: () => Promise<Original | null>
) => Promise<{ evidence: ReplyDigest } | null>

// Serialized only for the second, reply-specific grant. The signed-in author
// must be visible on the single dated reply directly attached to this comment.
function locate(field: HTMLElement, id: string, shown: typeof visible) {
  const row = field.closest('li,[role=listitem]')
  const replies = row?.querySelectorAll<HTMLElement>('[data-reply-id],[data-reply-to],[data-parent-id]')

  if (!row || replies?.length !== 1) {
    return null
  }

  const region = replies[0]
  const native = region.dataset.replyId
  const parents = [region.dataset.replyTo, region.dataset.parentId].filter(value => value !== undefined)

  for (const flag of [region.dataset.state, region.dataset.status]) {
    if (flag !== undefined && !/^(sent|published)$/i.test(flag)) {
      return null
    }
  }

  if (
    region.parentElement !== row ||
    !region.matches('article,section,div,blockquote') ||
    !shown(region) ||
    !/^(我的回复|本人回复|My reply|Your reply)$/i.test(region.getAttribute('aria-label')?.trim() || '') ||
    !native ||
    !/^[\w-]{1,96}$/.test(native) ||
    native === id ||
    parents.length !== 1 ||
    parents[0] !== id ||
    document.querySelectorAll('[data-reply-id="' + native + '"]').length !== 1 ||
    region.closest('a,button,[role=button],[data-pending],[data-draft],[aria-busy=true]') ||
    region.querySelector(
      'form,button,input,textarea,[contenteditable],[role=button],[data-error],[data-pending],[data-draft]'
    ) ||
    region.shadowRoot
  ) {
    return null
  }

  return { region, native }
}

function extract(
  original: Original,
  id: string,
  find: typeof locate,
  signed: OwnByline,
  shown: typeof visible,
  safe: typeof sensitiveLessonText,
  outline: typeof outlineRegion
) {
  const target = find(original.field, id, shown)

  if (!target) {
    return null
  }

  const { region, native } = target

  const bodies = region.querySelectorAll<HTMLElement>('[itemprop~="text"],[data-reply-body],p')
  const body = bodies[0]

  if (
    bodies.length !== 1 ||
    !body.matches('p,span,div') ||
    body.parentElement !== region ||
    body.childNodes.length !== 1 ||
    body.firstChild?.nodeType !== Node.TEXT_NODE ||
    body.shadowRoot ||
    !shown(body) ||
    !outline(null, [body], '', 'check') ||
    !signed(region, nodes => nodes.every(node => shown(node) && outline(null, [node], '', 'check')), safe)
  ) {
    return null
  }

  const posted = region.querySelector('time[itemprop="datePublished"]')?.getAttribute('datetime')
  const text = (body.innerText ?? body.textContent ?? '').trim()

  if (!posted || !text || text.length > 500 || safe(text, 'keyword')) {
    return null
  }

  return { body, native, text, posted }
}

async function read(
  challenge: string,
  actor: string,
  expires: number,
  hash: typeof digest,
  find: typeof locate,
  inspect: typeof extract,
  signed: OwnByline,
  shown: typeof visible,
  safe: typeof sensitiveLessonText,
  outline: typeof outlineRegion,
  original: Original,
  id: string,
  key: string,
  again: () => Promise<Original | null>
) {
  const value = inspect(original, id, find, signed, shown, safe, outline)

  if (!value) {
    return null
  }

  const identity = await hash([key, value.native])
  const author = await hash([challenge, 'author', await hash(actor)])
  const words = await hash([challenge, 'reply', key, identity, value.posted, value.text])
  const current = await again()

  if (!current || current.field !== original.field || current.text !== original.text || Date.now() >= expires) {
    return null
  }

  const next = inspect(current, id, find, signed, shown, safe, outline)

  if (
    !next ||
    next.body !== value.body ||
    next.native !== value.native ||
    next.posted !== value.posted ||
    next.text !== value.text
  ) {
    return null
  }

  return { evidence: { identity, author, words, posted: value.posted } }
}

export function replySource(challenge: string, actor: string, expires: number) {
  const fields = [
    JSON.stringify(challenge),
    JSON.stringify(actor),
    JSON.stringify(expires),
    digest.toString(),
    locate.toString(),
    extract.toString(),
    ownBylineSource(actor),
    visible.toString(),
    sensitiveLessonText.toString(),
    outlineRegion.toString()
  ]

  return '(' + read.toString() + ').bind(null,' + fields.join(',') + ')'
}
