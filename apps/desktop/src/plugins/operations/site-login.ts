import { inspectLoginPage } from './login-page'
import type { LoginObservation } from './login-state'
import type { Guest } from './types'

// Match the browser's default HTTPS port and host casing, keeping www and non-default ports distinct.
export function notificationOrigin(origin: string) {
  if (!/^https:\/\/[a-z0-9.-]+(?::[0-9]+)?$/i.test(origin)) {throw Error('无法核实通知页来源')}

  return new URL(origin).origin
}

// Serialized into the guest. Inspect only visible account controls, never cookies or form values.
export async function inspectSiteLogin(origin: string, site: string): Promise<LoginObservation> {
  const unknown = { state: 'unknown', account_id: '' } as const

  if (location.origin !== origin || location.protocol !== 'https:') {return unknown}

  const visible = (selector: string) =>
    [...document.querySelectorAll<HTMLElement>(selector)].filter(
      n =>
        n.getClientRects().length &&
        !n.closest('[hidden],[inert],[aria-hidden=true],article,[role=feed],.comment-item') &&
        (!n.checkVisibility || n.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))
    )

  const label = (n: HTMLElement) =>
    (n.getAttribute('aria-label') || n.title || n.innerText || n.textContent || '').replace(/\s/g, '')

  if (visible('[autocomplete=one-time-code],iframe[title*=captcha i],[class*=captcha i],[class*=verify-box i]').length)
    {return { state: 'verification', account_id: '' }}

  const nav =
    'header,nav,aside,[role=navigation],[role=banner],[role=menu],.navbar,.topbar,.user-menu,.weui-desktop-account,.account'

  const controls = visible('button,a,[role=button],[role=menuitem]').filter(el => el.closest(nav))

  if (
    visible('input[type=password],.login-panel,[class*=login-form i]').length ||
    controls.some(el => /^(?:立即|请|账号|去)?登录(?:[/／·|]?注册)?$|^(?:login|signin)$/i.test(label(el)))
  )
    {return { state: 'logged_out', account_id: '' }}

  const ids = new Set(
    controls.flatMap(el => {
      if (
        !(el instanceof HTMLAnchorElement) ||
        el.origin !== origin ||
        (!/^(我|我的|我的主页|个人主页|个人中心|我的账号|我的账户)$/.test(label(el)) &&
          !el.querySelector('img[alt*=头像]'))
      )
        {return []}

      const id = el.pathname.match(
        /^\/(?:u|user|users|profile|people|member|space|user\/profile)\/([\w.-]{1,100})\/?$/
      )?.[1]

      return id ? [id] : []
    })
  )

  if (ids.size === 1) {return { state: 'logged_in', account_id: [...ids][0] }}

  if (ids.size || !controls.some(n => /^(退出登录|退出账号|安全退出|logout|signout|退出)$/i.test(label(n))))
    {return unknown}

  const names = visible(
    site === 'wechat'
      ? '.weui-desktop-account__nickname,.account_nickname'
      : '[data-current-user-id],header .nickname,nav .nickname,.user-menu .username,[data-self-name]'
  )

  const values = new Set(
    names
      .map(n => n.dataset.currentUserId || n.dataset.selfName || label(n))
      .filter(v => v.length > 0 && v.length <= 64)
  )

  if (values.size !== 1) {return unknown}
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(origin + '|' + [...values][0]))

  return {
    state: 'logged_in',
    account_id:
      'web-' +
      Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0'))
        .join('')
        .slice(0, 24)
  }
}

export async function readSiteLogin(guest: Guest, site: string, origin: string): Promise<LoginObservation> {
  const url = guest.getURL()

  if (new URL(url).origin !== origin) {throw Error('网页已离开当前平台')}

  const login: LoginObservation = site.startsWith('manual-')
    ? await guest.executeJavaScript(
        '(' + inspectSiteLogin.toString() + ')(' + JSON.stringify(origin) + ',' + JSON.stringify(site) + ')'
      )
    : await guest.executeJavaScript('(' + inspectLoginPage.toString() + ')(' + JSON.stringify(site) + ',true)')

  if (url !== guest.getURL()) {throw Error('登录检查期间网页已变化')}

  if (site === 'wechat' && login.state === 'logged_in' && !login.account_id) {
    const detail: LoginObservation = await guest.executeJavaScript(
      '(' + inspectSiteLogin.toString() + ')(' + JSON.stringify(origin) + ',"wechat")'
    )

    if (detail.account_id) {return detail}
  }

  return login
}
