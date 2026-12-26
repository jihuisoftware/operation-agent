import type { sensitiveLessonText } from '../lesson-privacy'

type Area = 'main' | 'articles' | 'videos' | 'posts'
type Purpose = 'comments' | 'replies' | 'combined'
export type Channel = `${Area}:${Purpose}`

export interface Region {
  root: HTMLElement
  basis: 'label' | 'heading' | 'linked'
  channel: Channel
  list: 'ol' | 'ul' | 'list'
}

export function channelName(channel: Channel) {
  const [area, purpose] = channel.split(':') as [Area, Purpose]
  const prefixes = { main: '', articles: '文章 · ', videos: '视频 · ', posts: '帖子 · ' }
  const labels = { comments: '收到的评论', replies: '收到的回复', combined: '评论与回复' }

  return prefixes[area] + labels[purpose]
}

// Serialized into the webview. Only fixed meanings may cross the guest boundary.
// Position, row counts and generated element IDs are never a reusable identity.
export function commentRegions(
  visible: (node: HTMLElement) => boolean,
  privateText: typeof sensitiveLessonText
): Region[] | null {
  function meaning(label = ''): Purpose | null {
    if (/^(收到的评论|评论通知|Comments received|Comment notifications)$/i.test(label)) {
      return 'comments'
    }

    if (/^(收到的回复|Replies to you)$/i.test(label)) {
      return 'replies'
    }

    if (/^(评论与回复|评论和回复|Comments and replies)$/i.test(label)) {
      return 'combined'
    }

    return null
  }

  function areaName(label: string): Area | null {
    if (/^(文章(互动|通知|评论)?|Articles?)$/i.test(label)) {
      return 'articles'
    }

    if (/^(视频(互动|通知|评论)?|Videos?)$/i.test(label)) {
      return 'videos'
    }

    if (/^(帖子(互动|通知|评论)?|Posts?)$/i.test(label)) {
      return 'posts'
    }

    if (/^(通知|互动通知|消息通知|通知中心|Notifications)$/i.test(label)) {
      return 'main'
    }

    return null
  }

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

  function sectionName(section: Element): Area | null {
    const direct = section.getAttribute('aria-label')
    const ref = section.getAttribute('aria-labelledby')
    const area = direct === null ? null : areaName(direct.trim())

    if (ref === null) {
      return area
    }

    const title = document.getElementById(ref)

    if (!title || title.parentElement !== section || !title.matches('h1,h2,h3,[role=heading]') || !agrees(title, ref)) {
      return null
    }

    const linked = areaName(title.textContent?.trim() || '')

    return direct === null || linked === area ? linked : null
  }

  function area(root: HTMLElement, heading: HTMLElement | null): Area | null {
    const section = root.closest(':is(section,[role=region]):is([aria-label],[aria-labelledby])')
    const near = areaName(heading?.textContent?.trim() || '')

    if (!section) {
      return near || 'main'
    }

    const name = sectionName(section)

    if (!name || (near && near !== name)) {
      return null
    }

    return name
  }

  function publicLabels() {
    const labels = document.querySelectorAll<HTMLElement>(
      ':is(main,[role=main]) :is(section,[role=region],ol,ul,[role=list])[aria-label]'
    )

    return (
      labels.length <= 80 &&
      ![...labels].some(node => visible(node) && privateText(node.getAttribute('aria-label')!, 'field'))
    )
  }

  function adjacentHeading(root: HTMLElement) {
    const prior = root.previousElementSibling

    return prior instanceof HTMLElement && prior.matches('h1,h2,h3,[role=heading]') ? prior : null
  }

  function region(root: HTMLElement): Region | null | undefined {
    const heading = adjacentHeading(root)
    const direct = root.getAttribute('aria-label')
    const ref = root.getAttribute('aria-labelledby')
    const caption = heading && !heading.childElementCount ? meaning(heading.textContent?.trim()) : null
    const label = meaning(direct?.trim())

    if (!caption && !label) {
      return
    }

    if (!agrees(heading, ref) || (direct !== null && !label) || (label && caption && caption !== label)) {
      return null
    }

    const purpose = ref !== null ? caption : label || caption
    const section = area(root, heading)

    if (!purpose || !section) {
      return null
    }

    return {
      root,
      channel: `${section}:${purpose}`,
      basis: ref !== null ? 'linked' : label ? 'label' : 'heading',
      list: root.matches('ol') ? 'ol' : root.matches('ul') ? 'ul' : 'list'
    }
  }

  function safe(root: HTMLElement) {
    return (
      root.children.length > 0 &&
      root.children.length <= 30 &&
      !root.querySelector('ol,ul,[role=list],form,nav,header,[role=navigation],input,[role=textbox],[data-sensitive]')
    )
  }

  const lists = document.querySelectorAll<HTMLElement>('main :is(ol,ul,[role=list]),[role=main] :is(ol,ul,[role=list])')

  if (lists.length > 40 || !publicLabels()) {
    return null
  }

  const results: Region[] = []

  for (const root of lists) {
    if (!visible(root) || root.closest('article,nav,aside,[role=feed],[role=dialog],li,[role=listitem]')) {
      continue
    }

    const found = region(root)

    if (found === undefined) {
      continue
    }

    if (!found || !safe(root) || results.length === 3 || results.some(item => item.channel === found.channel)) {
      return null
    }

    results.push(found)
  }

  return results.length ? results : null
}

// Only draw transient outlines. No mouse events, scrolling, focus or DOM insertion.
export function outlineRegion(root: HTMLElement, fields: HTMLElement[], marker: string) {
  function exposed(node: HTMLElement) {
    const box = node.getBoundingClientRect()
    const x = box.left + box.width / 2
    const y = box.top + box.height / 2

    if (box.width <= 0 || box.height <= 0 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) {
      return false
    }

    const hit = document.elementFromPoint(x, y)

    return hit === node
  }

  const field = fields.find(exposed)

  if (!field || !root.contains(field)) {
    return false
  }

  for (const animation of document.getAnimations()) {
    if (animation.id === marker) {
      animation.cancel()
    }
  }

  for (const [node, color] of [
    [root, '#008576'],
    [field, '#bd5900']
  ] as const) {
    const outline = '3px solid ' + color
    node.animate(
      [
        { outline, outlineOffset: '-2px' },
        { outline, outlineOffset: '-2px' }
      ],
      { id: marker, duration: 4000 }
    )
  }

  return true
}
