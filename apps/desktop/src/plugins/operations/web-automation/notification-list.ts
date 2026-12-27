import { sensitiveLessonText } from '../lesson-privacy'
import type { Guest } from '../types'

import { outlineRegion } from './field-outline'
import { address, pageSource, visible } from './lesson-account'
import { type Channel, commentRegions, type Region } from './notification-regions'
import type { ReplyDigest } from './notification-self-reply'
import {type Matcher, matchingSource, type RowCheck} from './notification-target'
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
    { operation: 'read' } | { operation: 'mark'; marker: string } | RowCheck
  )

interface Reading {
  evidence?: ReplyDigest
  layouts: Layout[]
  rows?: CommentRows
  marked?: boolean
  proof?: string
}

// Serialized into the guest. During teaching, inspect labels and structure only.
// The second pass needs the same document, account and structure before reading any body.
async function scan(
  verify: () => Promise<{ actor: string } | null>,
  visible: (node: HTMLElement) => boolean,
  privateText: typeof sensitiveLessonText,
  regions: typeof commentRegions,
  outline: typeof outlineRegion,
  approved?: Selection,
  match?: Matcher
): Promise<Reading | null> {
  const page = await verify()

  if (!page) {
    return null
  }

  const { actor } = page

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

  function originalBody(row: HTMLElement) {
    const fields: HTMLElement[] = []

    for (const field of row.querySelectorAll<HTMLElement>('p,[data-comment-body]')) {
      const nested = field.closest('[data-reply-id],[data-reply-to],[data-parent-id],[data-reply-body]')

      if (!nested || nested === row || !row.contains(nested)) {
        fields.push(field)

        continue
      }

      // Do not silently narrow an ambiguous multi-paragraph comment.
      const reply = field.closest('[data-reply-id][aria-label]:is([data-reply-to],[data-parent-id])')

      if (!reply || reply.parentElement !== row || !reply.matches('article,section,div,blockquote')) {
        return null
      }
    }

    return fields.length === 1 ? fields[0] : null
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

    const field = originalBody(row)

    if (
      !field ||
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

  if (approved.operation === 'single') {
    const expected = JSON.stringify(approved.layout)
    const group = JSON.stringify(approved.group)

    const fresh = (login: {actor:string}|null) => {
      const active=login&&findLists(login.actor)

      if (!active || JSON.stringify(active.map(item=>item.layout))!==group) {return}

      return active.find(item=>JSON.stringify(item.layout)===expected)?.entries
    }

    const checked=await match?.(approved,entries,verify,fresh,read,outline)

    return checked ? { layouts,...checked } : null
  }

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

async function observe(guest: Guest, url: URL, site: string, approved?: Selection) {
  const args = [
    '()=>'+pageSource(url, site),
    visible.toString(),
    sensitiveLessonText.toString(),
    commentRegions.toString(),
    outlineRegion.toString()
  ]

  if (approved) {
    args.push(JSON.stringify(approved))
  }

  if (approved?.operation === 'single') {args.push(matchingSource(approved,approved.layout.actor))}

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

export async function checkRow(guest:Guest,origin:string,site:string,sample:ListSample,request:RowCheck) {
  const url = address(guest, origin, site)

  if(url.pathname!==sample.pathname){throw Error('网页已变化，请重新识别')}

  return observe(guest,url,site,{...request,group:sample.group,layout:sample.layout})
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
