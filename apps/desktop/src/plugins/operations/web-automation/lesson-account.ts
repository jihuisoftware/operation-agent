import { type PublicContext, publicContextSource, sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Guest } from '../types'

import { current, digest } from './surface'

export function address(guest: Guest, origin: string, site: string, manage = false) {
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
    (!(manage && path === '/') && !/^([/][a-z][a-z-]{0,27}){1,4}[/]?$/i.test(path)) ||
    sensitiveLessonText(path, 'field') ||
    blocked.test(path.replaceAll('-', '')) ||
    /[/-](dm|im|mail|pay|pm|send|sms|otp|pin|id|u|people|reset|security)(?:[/-]|$)/i.test(path)
  ) {
    throw Error(
      manage
        ? '请在本站打开普通页面，网址不能带参数、锚点或个人编号。'
        : '请在本站打开评论通知列表，网址不能带参数、锚点或个人编号。'
    )
  }

  current(guest, href)

  return url
}

export function visible(node: HTMLElement) {
  return (
    node.getClientRects().length > 0 &&
    !node.closest('[hidden],[inert],[aria-hidden=true],template') &&
    (!node.checkVisibility || node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))
  )
}

// Shared by the list reader and lesson management. Never inspect list rows or draft text here.
async function activePage(
  href: string,
  site: string,
  context: PublicContext,
  login: typeof inspectSiteLogin,
  privateText: typeof sensitiveLessonText,
  visible: (node: HTMLElement) => boolean
) {
  function publicLabels() {
    const labels = document.querySelectorAll<HTMLElement>(
      ':is(main,[role=main]) :is(section,[role=region],ol,ul,[role=list])[aria-label]'
    )

    return (
      labels.length <= 80 &&
      ![...labels].some(node => visible(node) && privateText(node.getAttribute('aria-label')!, 'field'))
    )
  }

  const url = new URL(href)

  const safe = () =>
    location.href === href &&
    !document.hidden &&
    context(url.origin, url.pathname) &&
    publicLabels() &&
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

  return { actor, documentTime: performance.timeOrigin }
}

export function pageSource(url: URL, site: string) {
  const args = [
    JSON.stringify(url.href),
    JSON.stringify(site),
    publicContextSource(),
    inspectSiteLogin.toString(),
    sensitiveLessonText.toString(),
    visible.toString()
  ]

  return '(' + activePage.toString() + ')(' + args.join(',') + ')'
}

export async function operator(guest: Guest, origin: string, site: string) {
  const url = address(guest, origin, site, true)
  const page: Awaited<ReturnType<typeof activePage>> = await guest.executeJavaScript(pageSource(url, site)).catch(() => null)
  current(guest, url.href)

  if (!page || !Number.isFinite(page.documentTime) || typeof page.actor !== 'string' ||
      !/^[\w.-]{1,100}$/.test(page.actor) || page.actor.startsWith('web-')) {
    throw Error('无法确认本站登录账号，或页面存在敏感区域。请打开普通页面并重新检查登录。')
  }

  const principal = await digest(page.actor)
  const sample = await digest([site, principal, page.documentTime, url.pathname])
  // Verification identifies a document independently of its current SPA path.
  const document = await digest([site, principal, page.documentTime])
  current(guest, url.href)

  return { actor: page.actor, sample, principal, document }
}
