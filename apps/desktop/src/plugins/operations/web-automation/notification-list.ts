import { type PublicContext, publicContextSource, sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Guest } from '../types'

import { current, digest } from './surface'

export interface ListRule {
  path_digest: string
  list: 'ol' | 'ul' | 'list'
  marker: 'comment' | 'notification' | 'id'
  body: 'p' | 'marked'
}

export type CommentRows = [string, string][]

interface Layout {
  list: ListRule['list']
  marker: ListRule['marker']
  body: ListRule['body']
  count: number
  documentTime: number
  actor: string
  basis: 'label' | 'heading' | 'linked'
}

export interface ListSample {
  layout: Layout
  pathname: string
  binding: { rule: ListRule; principal: string; sample: string }
}

// Serialized into the guest. During teaching, inspect labels and structure only.
// The second pass needs the same document, account and structure before reading any body.
async function scan(
  href: string,
  site: string,
  context: PublicContext,
  login: typeof inspectSiteLogin,
  privateText: typeof sensitiveLessonText,
  approved?: Layout
) {
  const url = new URL(href)

  const safe = () =>
    location.href === href &&
    context(url.origin, url.pathname) &&
    !document.querySelector(
      '.private-message,[data-private],[data-dm],[data-message-id],[data-chat],' +
        '[data-notification-type=private i],[data-notification-type=dm i],[role=alertdialog],[aria-modal=true]'
    )

  if (!safe()) {
    return null
  }

  const { state, account_id: actor } = await login(url.origin, site)

  if (!safe() || state !== 'logged_in' || !actor || actor.startsWith('web-') || !/^[\w.-]{1,100}$/.test(actor)) {
    return null
  }

  function visible(node: HTMLElement) {
    return (
      node.getClientRects().length > 0 &&
      !node.closest('[hidden],[inert],[aria-hidden=true],template') &&
      (!node.checkVisibility || node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))
    )
  }

  const label =
    /^(收到的评论|评论与回复|评论通知|收到的回复|评论和回复|Comments received|Comment notifications|Replies to you)$/i

  const privateRegion =
    '[data-type=chat i],[data-type=dm i],[data-type=private i],[data-type=direct i],' +
    '[data-notification-type=chat i],[data-notification-type=direct i],[aria-label*=私信],[aria-label*=私聊]'

  function agrees(heading: HTMLElement | null, ref: string | null) {
    if (heading && (!visible(heading) || heading.childElementCount || privateText(heading.textContent || ''))) {
      return false
    }

    return (
      ref === null ||
      Boolean(
        ref && heading?.id === ref && [...document.querySelectorAll('[id]')].filter(el => el.id === ref).length === 1
      )
    )
  }

  function basisFor(node: HTMLElement): Layout['basis'] | null {
    if (!visible(node) || node.closest('article,nav,aside,[role=feed],[role=dialog],li,[role=listitem]')) {
      return null
    }

    const prior = node.previousElementSibling
    const heading = prior instanceof HTMLElement && prior.matches('h1,h2,h3,[role=heading]') ? prior : null
    const direct = node.getAttribute('aria-label')?.trim()
    const ref = node.getAttribute('aria-labelledby')

    if (!agrees(heading, ref)) {
      return null
    }

    if (direct !== undefined && !label.test(direct)) {
      return null
    }

    if (direct && !ref) {
      return 'label'
    }

    if (!heading || !label.test(heading.textContent?.trim() || '')) {
      return null
    }

    return ref ? 'linked' : 'heading'
  }

  function area() {
    const lists = document.querySelectorAll<HTMLElement>(
      'main :is(ol,ul,[role=list]),[role=main] :is(ol,ul,[role=list])'
    )

    if (lists.length > 40) {
      return null
    }

    const matches = [...lists].map(root => ({ root, basis: basisFor(root) })).filter(item => item.basis)

    if (matches.length !== 1) {
      return null
    }

    const { root, basis } = matches[0]

    if (
      !basis ||
      root.closest(privateRegion) ||
      root.querySelector(privateRegion) ||
      root.querySelector('ol,ul,[role=list],form,nav,header,[role=navigation],input,[role=textbox],[data-sensitive]') ||
      !root.children.length ||
      root.children.length > 30
    ) {
      return null
    }

    const list = root.matches('ol') ? 'ol' : root.matches('ul') ? 'ul' : 'list'

    return { root, basis, list } as const
  }

  function identity(row: HTMLElement) {
    const comment = row.dataset.commentId
    const notice = row.dataset.notificationId
    const native = /^comment-([\w-]+)$/.test(row.id) ? row.id : undefined
    const id = comment ?? notice ?? native

    if (
      !id ||
      !/^[\w-]{1,96}$/.test(id) ||
      [comment, notice, native].filter(value => value !== undefined).length !== 1
    ) {
      return null
    }

    const marker = comment ? 'comment' : notice ? 'notification' : 'id'

    return { id, marker } as const
  }

  function item(row: Element) {
    if (
      !(row instanceof HTMLElement) ||
      !row.matches('li,[role=listitem]') ||
      !visible(row) ||
      row.querySelector('li,[role=listitem],[data-comment-id],[data-notification-id]') ||
      row.hasAttribute('data-id') ||
      row.shadowRoot
    ) {
      return null
    }

    for (const kind of [row.dataset.type, row.dataset.notificationType]) {
      if (kind !== undefined && !/^(reply|comment)$/i.test(kind)) {
        return null
      }
    }

    const bodies = row.querySelectorAll<HTMLElement>('p,[data-comment-body]')
    const field = bodies[0]

    if (
      bodies.length !== 1 ||
      !field.matches('p,span,div') ||
      !visible(field) ||
      field.childNodes.length !== 1 ||
      field.firstChild?.nodeType !== Node.TEXT_NODE ||
      field.closest('a,button,[role=button],[role=link],label,code,pre') ||
      field.shadowRoot
    ) {
      return null
    }

    return field
  }

  function collect(region: NonNullable<ReturnType<typeof area>>, actor: string) {
    const { root, list, basis } = region
    const entries: { id: string; field: HTMLElement }[] = []
    const ids = new Set<string>()
    let layout: Layout | undefined

    for (const row of root.children) {
      const field = item(row)
      const key = row instanceof HTMLElement && identity(row)

      if (!field || !key || ids.has(key.id)) {
        return null
      }

      const { id, marker } = key
      const body = field.hasAttribute('data-comment-body') ? 'marked' : 'p'

      if (layout && (marker !== layout.marker || body !== layout.body)) {
        return null
      }

      layout = { list, marker, body, basis, count: root.children.length, documentTime: performance.timeOrigin, actor }
      ids.add(id)
      entries.push({ id, field })
    }

    return layout && Number.isFinite(layout.documentTime) ? { layout, entries } : null
  }

  const region = area()
  const result = region && collect(region, actor)

  if (!result) {
    return null
  }

  const { layout, entries } = result

  if (!approved) {
    return { layout }
  }

  if (JSON.stringify(layout) !== JSON.stringify(approved)) {
    return null
  }

  const rows: CommentRows = []

  for (const { id, field } of entries) {
    const text = (field.innerText ?? field.textContent ?? '').trim()

    if (!text || text.length > 2000 || privateText(text, 'keyword')) {
      return null
    }

    rows.push([id, text])
  }

  return { layout, rows }
}

function address(guest: Guest, origin: string, site: string) {
  const href = guest.getURL()
  const url = new URL(href)
  const path = url.pathname

  const blocked =
    /account|admin|auth|billing|captcha|chat|checkout|confirm|contact|cookie|delete|direct|email|login|logout|member|message|order|passw|payment|private|profile|publish|secret|session|setting|signin|signup|submit|token|upload|user|verify|wallet/i

  if (
    !/^manual-[a-f0-9]{32}$/.test(site) ||
    url.protocol !== 'https:' ||
    href !== origin + path ||
    url.origin !== origin ||
    !/^([/][a-z][a-z-]{0,27}){1,4}[/]?$/i.test(path) ||
    sensitiveLessonText(path, 'field') ||
    blocked.test(path.replaceAll('-', '')) ||
    /[/-](dm|im|mail|pay|pm|send|sms|otp|pin|id|u|people|reset|security)(?:[/-]|$)/i.test(path)
  ) {
    throw Error('请在本站打开评论通知列表，网址不能带参数、锚点或个人编号。')
  }

  current(guest, href)

  return url
}

async function observe(guest: Guest, url: URL, site: string, approved?: Layout) {
  const args = [
    JSON.stringify(url.href),
    JSON.stringify(site),
    publicContextSource(),
    inspectSiteLogin.toString(),
    sensitiveLessonText.toString()
  ]

  if (approved) {
    args.push(JSON.stringify(approved))
  }

  const result: Awaited<ReturnType<typeof scan>> = await guest.executeJavaScript(
    '(' + scan.toString() + ')(' + args.join(',') + ')'
  )

  current(guest, url.href)

  if (!result?.layout) {
    throw Error('无法确认本人账号和唯一的评论列表，或页面已变化、含敏感内容。请在网站核对。')
  }

  return result
}

export async function inspectList(guest: Guest, origin: string, site: string): Promise<ListSample> {
  const url = address(guest, origin, site)
  const { layout } = await observe(guest, url, site)
  const { actor, documentTime, list, marker, body } = layout
  const principal = await digest(actor)
  const path_digest = await digest([site, url.pathname, layout.basis])
  const sample = await digest([site, principal, documentTime])
  current(guest, url.href)

  return { pathname: url.pathname, layout, binding: { rule: { path_digest, list, marker, body }, sample, principal } }
}

export async function readList(guest: Guest, origin: string, site: string, sample: ListSample) {
  const url = address(guest, origin, site)

  if (url.pathname !== sample.pathname) {
    throw Error('网址已变化，请重新识别')
  }

  const { rows } = await observe(guest, url, site, sample.layout)

  if (!rows?.length || rows.length !== sample.layout.count) {
    throw Error('评论列表已变化，请重新识别')
  }

  return rows
}
