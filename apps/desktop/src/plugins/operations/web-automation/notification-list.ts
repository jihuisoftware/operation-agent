import { type PublicContext, publicContextSource, sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Guest } from '../types'

import { type Channel, commentRegions, outlineRegion, type Region } from './notification-regions'
import { current, digest } from './surface'

export interface ListRule {
  channel: Channel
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
  basis: Region['basis']
  channel: Channel
}

export interface ListSample {
  layout: Layout
  group: Layout[]
  pathname: string
  binding: { rule: ListRule; principal: string; sample: string }
}

type Selection = Pick<ListSample, 'layout' | 'group'> & { expires: number } & (
    { operation: 'read' } | { operation: 'mark'; marker: string }
  )

interface Reading {
  layouts: Layout[]
  rows?: CommentRows
  marked?: boolean
}

// Serialized into the guest. During teaching, inspect labels and structure only.
// The second pass needs the same document, account and structure before reading any body.
async function scan(
  href: string,
  site: string,
  context: PublicContext,
  login: typeof inspectSiteLogin,
  privateText: typeof sensitiveLessonText,
  regions: typeof commentRegions,
  outline: typeof outlineRegion,
  approved?: Selection
): Promise<Reading | null> {
  const url = new URL(href)

  const safe = () =>
    location.href === href &&
    context(url.origin, url.pathname) &&
    !document.querySelector(
      '.private-message,[data-private],[data-dm],[data-message-id],[data-chat],' +
        '[data-notification-type=private i],[data-notification-type=dm i],[role=alertdialog],[aria-modal=true],' +
        '[data-type=chat i],[data-type=dm i],[data-type=private i],[data-type=direct i],' +
        '[data-notification-type=chat i],[data-notification-type=direct i]'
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

  function collect(region: Region, actor: string, ids: Set<string>) {
    const { root, list, basis, channel } = region
    const privateRegion = '[aria-label*=私信],[aria-label*=私聊]'

    if (root.closest(privateRegion) || root.querySelector(privateRegion)) {
      return null
    }

    const entries: { id: string; field: HTMLElement }[] = []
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

      layout = {
        list,
        marker,
        body,
        basis,
        channel,
        count: root.children.length,
        documentTime: performance.timeOrigin,
        actor
      }
      ids.add(id)
      entries.push({ id, field })
    }

    return layout && Number.isFinite(layout.documentTime) ? { layout, entries, root } : null
  }

  function findLists(actor: string) {
    const entries = regions(visible, privateText)

    if (!entries) {
      return null
    }

    const ids = new Set<string>()
    const lists = []

    for (const entry of entries) {
      const list = collect(entry, actor, ids)

      if (!list) {
        return null
      }

      lists.push(list)
    }

    return lists
  }

  function read(entries: { id: string; field: HTMLElement }[]) {
    const rows: CommentRows = []

    for (const { id, field } of entries) {
      const text = (field.innerText ?? field.textContent ?? '').trim()

      if (!text || text.length > 2000 || privateText(text, 'keyword')) {
        return null
      }

      rows.push([id, text])
    }

    return rows
  }

  const results = findLists(actor)

  if (!results) {
    return null
  }

  const layouts = results.map(item => item.layout)

  if (!approved) {
    return { layouts }
  }

  if (
    !Number.isFinite(approved.expires) ||
    Date.now() >= approved.expires ||
    JSON.stringify(layouts) !== JSON.stringify(approved.group)
  ) {
    return null
  }

  const selected = results.find(item => JSON.stringify(item.layout) === JSON.stringify(approved.layout))

  if (!selected) {
    return null
  }

  const { root, entries } = selected

  if (approved.operation === 'mark') {
    return {
      layouts,
      marked: outline(
        root,
        entries.map(entry => entry.field),
        approved.marker
      )
    }
  }

  const rows = read(entries)

  return rows ? { layouts, rows } : null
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

async function observe(guest: Guest, url: URL, site: string, approved?: Selection) {
  const args = [
    JSON.stringify(url.href),
    JSON.stringify(site),
    publicContextSource(),
    inspectSiteLogin.toString(),
    sensitiveLessonText.toString(),
    commentRegions.toString(),
    outlineRegion.toString()
  ]

  if (approved) {
    args.push(JSON.stringify(approved))
  }

  const result: Awaited<ReturnType<typeof scan>> = await guest.executeJavaScript(
    '(' + scan.toString() + ')(' + args.join(',') + ')'
  )

  current(guest, url.href)

  if (!result?.layouts?.length || result.layouts.length > 3) {
    throw Error('无法确认本人账号或区分评论栏目。请检查重复栏目、验证码、私信和列表结构。')
  }

  return result
}

export async function inspectLists(guest: Guest, origin: string, site: string): Promise<ListSample[]> {
  const url = address(guest, origin, site)
  const { layouts: group } = await observe(guest, url, site)
  const { actor, documentTime } = group[0]
  const principal = await digest(actor)
  const sample = await digest([site, principal, documentTime])

  const result = await Promise.all(
    group.map(async layout => {
      const { list, marker, body, channel } = layout
      const path_digest = await digest([site, url.pathname, layout.basis])

      return {
        pathname: url.pathname,
        layout,
        group,
        binding: { rule: { path_digest, list, marker, body, channel }, sample, principal }
      }
    })
  )

  current(guest, url.href)

  return result
}

export async function markList(
  guest: Guest,
  origin: string,
  site: string,
  sample: ListSample,
  marker: string,
  expires: number
) {
  const url = address(guest, origin, site)

  if (url.pathname !== sample.pathname) {
    throw Error('网址已变化，请重新识别')
  }

  const { marked } = await observe(guest, url, site, {
    layout: sample.layout,
    group: sample.group,
    operation: 'mark',
    expires,
    marker
  })

  if (!marked) {
    throw Error('目标栏目不在当前视野中或被遮挡。请手动滚动到该栏目，再重新识别。')
  }
}

export async function readList(guest: Guest, origin: string, site: string, sample: ListSample, expires: number) {
  const url = address(guest, origin, site)

  if (url.pathname !== sample.pathname) {
    throw Error('网址已变化，请重新识别')
  }

  const { rows } = await observe(guest, url, site, {
    layout: sample.layout,
    group: sample.group,
    operation: 'read',
    expires
  })

  if (!rows?.length || rows.length !== sample.layout.count) {
    throw Error('评论列表已变化，请重新识别')
  }

  return rows
}
