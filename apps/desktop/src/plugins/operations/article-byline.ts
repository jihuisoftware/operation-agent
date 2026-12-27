import type { TrialWebCheck } from './article-reader'
import type { sensitiveLessonText } from './lesson-privacy'

export function attributionWarning(check: TrialWebCheck) {
  if (!check.disputes?.length) {return ''}
  const labels = {text: '标题或正文', author: '署名', day: '发布日期'}
  const fields = check.disputes.map(field => labels[field]).join('、')
  const next = check.disputes.some(field => field !== 'text') ? '请选择「同时核对公开署名和日期」。' : '请重新核对网页文字。'

  return fields + '仍有差异，原始读数保留，暂停用于经营分析。' + next
}

export function bylineText(check: TrialWebCheck) {
  if (!check.byline) {return '未核验发布账号和日期。'}
  const labels = { same: '一致', different: '有差异', unknown: '无法核对' }
  const {author, day} = check.byline

  return `公开署名标识${labels[author]}，发布日期${labels[day]}。仅对照公开页面，不能证明账号归属。`
}

type Visible = (elements: HTMLElement[]) => boolean
type Fingerprint = (path: string, title: string, text: string) => Promise<string>

interface Words {
  layout: string
  title: string
  text: string
}

export type BylineReader = (root: Element, words: Words, path: string, visible: Visible,
  privateText: typeof sensitiveLessonText) => Promise<{ layout: string; digest: string; author: string; published: string }>

// Serialized into the guest. Never follow the author link, read out a nickname,
// inspect arbitrary metadata, or pass an account ID back to the host.
function unique(root: Element, selector: string, visible: Visible) {
  const nodes = root.querySelectorAll<HTMLElement>(selector)

  if (nodes.length !== 1) {return}
  const node = nodes[0]
  const parent = node.parentElement

  if (parent !== root && !(parent?.tagName === 'HEADER' && parent.parentElement === root && parent.querySelector(':scope > h1'))) {return}

  if (visible([node]) && node.textContent?.trim()) {return node}
}

function identifier(node: HTMLElement | undefined, privateText: typeof sensitiveLessonText) {
  if (!node?.matches('a[rel~="author" i][href]')) {return ''}
  const href = node.getAttribute('href')!
  const path = href.startsWith(location.origin + '/') ? href.slice(location.origin.length) : href
  const match = /^\/(?:user\/|profile\/|@)([a-zA-Z0-9_-]{1,80})\/?$/.exec(path)

  if (!match || privateText(match[1], 'keyword')) {return ''}

  if (node.hasAttribute('data-author-id') && node.dataset.authorId !== match[1]) {return ''}

  return match[1]
}

function instant(node: HTMLElement | undefined) {
  if (!node?.matches('time[itemprop="datePublished"][datetime]')) {return ''}
  const value = node.getAttribute('datetime')!

  return /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)$/.test(value) &&
    !value.endsWith('-00:00') && Number.isFinite(Date.parse(value)) ? value : ''
}

async function sample(challenge: string, fingerprint: Fingerprint, single: typeof unique, account: typeof identifier,
  date: typeof instant, root: Element, words: Words, path: string, visible: Visible, privateText: typeof sensitiveLessonText) {
  const id = account(single(root, 'a[rel~="author" i],[itemprop~="author"],[data-author-id]', visible), privateText)
  const published = date(single(root, '[itemprop~="datePublished"]', visible))
  const hash = id && await crypto.subtle.digest('SHA-256', new TextEncoder().encode(challenge + ':' + id))
  const author = hash ? Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('') : ''

  return { layout: words.layout, digest: await fingerprint(path, words.title, words.text), author, published }
}

export type OwnByline = (root: Element, visible: Visible, privateText: typeof sensitiveLessonText) => boolean

function matches(expected: string, single: typeof unique, account: typeof identifier, date: typeof instant,
  root: Element, visible: Visible, privateText: typeof sensitiveLessonText) {
  const author = single(root, 'a[rel~="author" i],[itemprop~="author"],[data-author-id]', visible)

  return !!expected && account(author, privateText) === expected &&
    !!date(single(root, '[itemprop~="datePublished"]', visible))
}

export function ownBylineSource(expected: string) {
  const args = [JSON.stringify(expected), unique.toString(), identifier.toString(), instant.toString()]

  return '(' + matches.toString() + ').bind(null,' + args.join(',') + ')'
}

export function bylineSource(challenge: string, fingerprint: Fingerprint) {
  const args = [JSON.stringify(challenge), fingerprint.toString(), unique.toString(), identifier.toString(), instant.toString()]

  return '(' + sample.toString() + ').bind(null,' + args.join(',') + ')'
}
