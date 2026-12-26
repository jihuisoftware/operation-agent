import { sensitiveLessonText } from '../lesson-privacy'

import { digest } from './surface'

const builtIn = new Set(['/drafts/new', '/draft/new', '/articles/new', '/posts/new'])

export const purposes = {
  draft: '新建草稿',
  article: '新建文章',
  post: '新建帖子'
}
export type DraftPurpose = keyof typeof purposes

export interface DraftRoute {
  path: string
  intent?: DraftPurpose
  path_digest?: string
}

// Inspect a static editor location only. Account IDs, query strings and action
// URLs do not belong in a reusable field demonstration.
export function safeDraftPath(path: string, sensitive: typeof sensitiveLessonText) {
  if (!/^([/][a-z][a-z-]{0,27}){1,4}[/]?$/i.test(path) || sensitive(path, 'field')) {
    return false
  }

  const unsafe = /account|admin|auth|billing|captcha|chat|checkout|comment|confirm|contact|cookie|delete|direct|edit(?!or)|email|inbox|invite|login|logout|member|message|notify|notification|order|password|payment|private|profile|publish|reply|secret|session|setting|signin|signup|submit|token|upload|user|verify|wallet/i

  return !unsafe.test(path.replaceAll('-', '')) && !/[/-](dm|im|mail|pay|pm|send|sms|otp|pin|id|u|people|reset|security)(?:[/-]|$)/i.test(path)
}

export function draftAddress(href: string, origin: string, site: string) {
  const url = new URL(href)
  const pathname = url.pathname
  const learned = !builtIn.has(pathname)

  if (!/^manual-[a-f0-9]{32}$/.test(site) || url.protocol !== 'https:' || url.origin !== origin ||
      href !== origin + pathname || (learned && !safeDraftPath(pathname, sensitiveLessonText))) {
    throw Error('请在本站打开空白新建页，网址不能带参数、锚点或个人编号。')
  }

  return { pathname, learned }
}

// Serialized into the guest. Only a bounded purpose code crosses this boundary.
export function classifyEntry(title: string): DraftPurpose | null {
  if (/^(新建草稿|创建草稿|new draft|create draft)$/i.test(title)) {return 'draft'}

  if (/^(写文章|新建文章|撰写文章|创建文章|new article|write (an )?article|create article)$/i.test(title)) {return 'article'}

  if (/^(发帖|新建帖子|撰写帖子|创建帖子|new post|write (a )?post|create post)$/i.test(title)) {return 'post'}

  return null
}

export type PurposeCheck = (form: HTMLFormElement, sensitive: typeof sensitiveLessonText, learned: boolean) =>
  DraftPurpose | null | undefined

export function purposeSource() {
  return '(' + creationPurpose.toString() + ').bind(null,' + classifyEntry.toString() + ')'
}

function creationPurpose(classify: typeof classifyEntry, form: HTMLFormElement, sensitive: typeof sensitiveLessonText, learned: boolean) {
  const roots = document.querySelectorAll('main,[role="main"]')
  const root = roots[0]

  if (roots.length !== 1 || !root.contains(form)) {
    return null
  }

  const headings = root.querySelectorAll<HTMLElement>('h1,[role="heading"][aria-level="1"]')
  const heading = headings[0]

  if (headings.length > 1 || heading?.childElementCount) {
    return null
  }

  const title = (heading?.textContent || '').trim()
  const hints = ['name', 'id', 'aria-label', 'aria-description', 'title']
  const unsafe = /私信|私聊|评论|回复|支付|付款|收款|订单|发布确认|确认发布|登录|密码|message|inbox|comment|reply|payment|checkout|logout|login/i
  const context = [document.title, title, ...[root, form, ...headings].flatMap(node => hints.map(key => node.getAttribute(key) || ''))]

  if (context.some(hint => sensitive(hint, 'field') || unsafe.test(hint))) {
    return null
  }

  if (!learned) { return undefined }

  if (!heading || !heading.getClientRects().length ||
      heading.closest('[hidden],[inert],[aria-hidden=true],aside,nav,article,[role="button"]') ||
      heading.checkVisibility?.({ checkOpacity: true, checkVisibilityCSS: true }) === false) {
    return null
  }

  return classify(title)
}

export async function draftRoute(site: string, pathname: string, intent: unknown): Promise<DraftRoute> {
  if (builtIn.has(pathname)) {
    return { path: pathname }
  }

  if (intent !== 'post' && intent !== 'article' && intent !== 'draft') {
    throw Error('请打开有明确新建标题的空白文章、帖子或草稿页。')
  }

  return { path: 'learned', intent, path_digest: await digest([site, pathname]) }
}
