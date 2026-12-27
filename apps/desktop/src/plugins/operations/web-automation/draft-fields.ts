import { sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Guest } from '../types'

import { draftAddress, draftRoute, type DraftRoute, type PurposeCheck, purposeSource } from './draft-route'
import { current, digest } from './surface'

export interface DraftRule extends DraftRoute {
  title: 'title' | 'headline' | 'semantic'
  body: 'body' | 'content' | 'plaintext' | 'semantic'
  field_digest?: string
  order: 'title-first' | 'body-first'
}

export interface DraftSample {
  pathname: string
  documentTime: number
  principal: string
  sample: string
  rule: DraftRule
  limits: { title: number; body: number }
}

// Only the writing script can retain these node references across a repaint.
export interface WrittenFields {
  form: HTMLFormElement
  title: HTMLInputElement
  body: HTMLTextAreaElement | HTMLDivElement
  literal: ChildNode | null
}

// Serialized into the guest. Inspection always requires empty fields. During
// readback only the exact nodes just written may be occupied.
export function fields(
  url: string,
  sensitive: typeof sensitiveLessonText,
  purpose: PurposeCheck,
  learned: boolean,
  written?: WrittenFields
) {
  if (
    location.href !== url ||
    document.querySelector(
      'iframe,base,[data-private],[data-sensitive],[role="log"],dialog,[role="dialog"],' +
        '[aria-busy="true"],[data-captcha],[class*=captcha i],[class*=verify-box i],select,[form],[formaction]'
    )
  ) {
    return null
  }

  const forms = document.querySelectorAll('form')
  const controls = document.querySelectorAll('input,textarea,[role="textbox"],[contenteditable]')

  if (forms.length !== 1 || controls.length !== 2) {
    return null
  }

  const form = forms[0]

  if (
    (written && written.form !== form) ||
    !form.closest('main,[role="main"]') ||
    form.matches('[target],[onsubmit]') ||
    (form.hasAttribute('action') && form.getAttribute('action') !== location.pathname)
  ) {
    return null
  }

  function safe(node: HTMLElement) {
    if (
      !node.getClientRects().length ||
      node.matches(':disabled,[readonly],[oninput],[onbeforeinput],[onchange],[aria-labelledby],[aria-describedby],[autocomplete]:not([autocomplete="off" i])') ||
      node.closest('[hidden],[inert],[aria-hidden=true],[aria-disabled=true],[aria-readonly=true],aside,nav') ||
      node.checkVisibility?.({ checkOpacity: true, checkVisibilityCSS: true }) === false
    ) {
      return false
    }

    const hints = ['name', 'id', 'aria-label', 'aria-placeholder', 'aria-description', 'placeholder', 'data-placeholder', 'title', 'autocomplete']

    return hints.every(key => !sensitive(node.getAttribute(key) || '', 'field'))
  }

  function native(node: HTMLInputElement | HTMLTextAreaElement) {
    return (
      !node.hasAttribute('contenteditable') &&
      (written ? node === written.title || node === written.body : node.matches(':placeholder-shown')) &&
      safe(node) &&
      !Array.from(node.labels ?? []).some(
        label =>
          Array.from(label.children).some(child => child !== node) ||
          Array.from(label.childNodes).some(child => child !== node && sensitive(child.textContent || '', 'field'))
      )
    )
  }

  const titleLabel = /^(标题|文章标题|请输入标题|Title|Headline)$/i
  const bodyLabel = /^(正文|文章正文|请输入正文|Body|Content)$/i

  function labelled(node: HTMLInputElement | HTMLTextAreaElement, role: RegExp) {
    const label = node.getAttribute('aria-label')?.trim() || ''
    const name = node.name
    const unsafe = /auth|account|card|chat|comment|contact|cookie|direct|email|inbox|login|mail|message|order|otp|pass|pay|phone|private|profile|publish|reply|secret|session|sms|submit|token|verify|wallet|^dm|^pm|^msg|^pwd|私信|评论|回复|支付|订单|登录|发布/i

    if (!role.test(label) || (name && !/^[a-z][a-z_-]{0,47}$/i.test(name)) ||
        /^(title|headline|body|content|plaintext|dm|pm|im)$/i.test(name) ||
        [name, node.id, node.title].some(value => unsafe.test(value.replace(/[_-]/g, '')))) {
      return false
    }

    // A contradictory visible label takes precedence over accessibility hints.
    return Array.from(node.labels ?? []).every(container => {
      const visible = Array.from(container.childNodes).filter(child => child !== node)
        .map(child => child.textContent).join('').trim()

      return role.test(visible)
    })
  }

  function fieldKind(node: HTMLInputElement | HTMLTextAreaElement, role: RegExp, names: string[]) {
    if (!native(node) || !role.test(node.placeholder.trim())) {return null}

    if (names.includes(node.name)) {
      const hint = node.getAttribute('aria-label')?.trim()

      return !hint || role.test(hint) ? node.name : null
    }

    return labelled(node, role) ? 'semantic' : null
  }

  function plain(node: HTMLDivElement) {
    // Never treat rendered markup as the approved literal, even if it looks identical.
    const content = written
      ? node === written.body && node.childNodes.length === 1 && node.firstChild === written.literal &&
        written.literal?.nodeType === Node.TEXT_NODE
      : !node.hasChildNodes()

    return (
      node.matches('div[contenteditable="plaintext-only" i][role="textbox"][aria-multiline="true"]') &&
      !node.closest('label,[is],[data-lexical-editor],[data-slate-editor],.ProseMirror') &&
      !node.matches('[maxlength],[data-maxlength],[aria-valuemax]') &&
      content &&
      !node.shadowRoot &&
      bodyLabel.test(node.getAttribute('aria-label')?.trim() || '') &&
      ['pre', 'pre-wrap', 'break-spaces'].includes(window.getComputedStyle(node).whiteSpace) &&
      safe(node)
    )
  }

  function editor(node: HTMLTextAreaElement | HTMLDivElement) {
    if (node instanceof HTMLTextAreaElement) {
      const body = fieldKind(node, bodyLabel, ['body', 'content'])

      return body ? { body, bodyLimit: node.maxLength } : null
    }

    return plain(node) ? { body: 'plaintext', bodyLimit: -1 } : null
  }

  function pair() {
    const title = form.querySelector('input')
    const body = form.querySelector<HTMLTextAreaElement | HTMLDivElement>('textarea,div[contenteditable]')

    if (!title || title.type !== 'text' || !body || (title.name && title.name === body.getAttribute('name'))) {
      return null
    }

    return { title, body }
  }

  const nodes = pair()

  if (!nodes) {return null}

  const { title, body } = nodes
  const heading = fieldKind(title, titleLabel, ['title', 'headline'])
  const region = editor(body)
  const intent = purpose(form, sensitive, learned)

  if (!heading || !region || intent === null) {
    return null
  }

  const semantic = heading === 'semantic' || region.body === 'semantic'

  const binding = semantic ? JSON.stringify([location.origin, ...[title, body].map(node => [
    node.getAttribute('name'), node.getAttribute('placeholder'), node.getAttribute('aria-label')
  ])]) : null

  return {
    title: heading,
    binding,
    titleLimit: title.maxLength,
    intent,
    ...region,
    order: controls[0] === title ? 'title-first' : 'body-first',
    documentTime: performance.timeOrigin
  }
}

// Raw site identifiers must never leave the guest. The digest only identifies
// the demonstrated shape, and grants no authority to transfer text.
async function describe(
  current: ReturnType<typeof fields>,
  hash: typeof digest,
  login: typeof inspectSiteLogin,
  origin: string,
  site: string
) {
  if (!current) {return null}

  const { binding, ...shape } = current
  const proof = binding ? { field_digest: await hash(binding) } : {}

  return { shape: { ...shape, ...proof }, account: await login(origin, site) }
}

function validBinding(shape: DraftRule) {
  if (shape.title === 'semantic' || shape.body === 'semantic') {
    return typeof shape.field_digest === 'string' && /^[a-f0-9]{64}$/.test(shape.field_digest)
  }

  return shape.field_digest === undefined
}

export async function inspectDraft(guest: Guest, origin: string, site: string): Promise<DraftSample> {
  const href = guest.getURL()
  const { pathname, learned } = draftAddress(href, origin, site)

  current(guest, href)
  const args = [JSON.stringify(href), sensitiveLessonText.toString(), purposeSource(), JSON.stringify(learned)]
  const scan = '(' + fields.toString() + ')(' + args.join(',') + ')'
  const inputs = [scan, digest.toString(), inspectSiteLogin.toString(), JSON.stringify(origin), JSON.stringify(site)]
  const result = await guest.executeJavaScript('(' + describe.toString() + ')(' + inputs.join(',') + ')')

  current(guest, href)
  const shape = result?.shape
  const id = result?.account?.account_id

  if (
    !shape ||
    !Number.isFinite(shape.documentTime) ||
    ![shape.titleLimit, shape.bodyLimit].every(value => Number.isSafeInteger(value) && value >= -1) ||
    !['title', 'headline', 'semantic'].includes(shape.title) ||
    !['body', 'content', 'plaintext', 'semantic'].includes(shape.body) ||
    !validBinding(shape) ||
    (shape.body === 'plaintext' && shape.bodyLimit !== -1) ||
    !['title-first', 'body-first'].includes(shape.order)
  ) {
    throw Error('没有找到唯一的空白标题和正文框，或页面存在敏感控件。新路径还需明确的新建页标题。')
  }

  if (
    result.account?.state !== 'logged_in' ||
    typeof id !== 'string' ||
    !/^[\w.-]{1,100}$/.test(id) ||
    id.startsWith('web-')
  ) {
    throw Error('无法核对登录账号，请先在当前窗口检查登录。')
  }

  const route = await draftRoute(site, pathname, shape.intent)
  const principal = await digest(id)
  const sample = await digest([site, principal, shape.documentTime])
  current(guest, href)

  return {
    pathname,
    documentTime: shape.documentTime,
    principal,
    sample,
    rule: { ...route, title: shape.title, body: shape.body, order: shape.order,
      ...(shape.field_digest ? {field_digest: shape.field_digest} : {}) },
    limits: { title: shape.titleLimit, body: shape.bodyLimit }
  }
}
