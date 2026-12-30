import type { BrowserExecution } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { waitForRead } from './browser-wait'
import { readSiteLogin } from './site-login'
import type { Guest } from './types'
import { current, inspect } from './web-automation/surface'

const center = 'https://message.bilibili.com'

const tabs = [
  { route: 'reply', source: 'reply', label: '回复我的' },
  { route: 'at', source: 'reply', label: '@我的' },
  { route: 'love', source: 'reaction', label: '收到的赞' }
] as const

interface Notice {
  id: string
  text: string
  time_label: string
  time_absolute: string
  native?: string
  tab?: string
  comment?: string
}

// Serialized into the guest. A hash change can precede the corresponding list render.
export function bilibiliRows(route: (typeof tabs)[number]['route']): Notice[] | null {
  if (location.href !== 'https://message.bilibili.com/#/' + route) {
    throw Error('B 站通知栏目已变化')
  }

  const visible = (el: HTMLElement) =>
    el.getClientRects().length > 0 &&
    !el.closest('[hidden],[inert],[aria-hidden=true],form,[data-private],.chat-list,.conversation,.private-message') &&
    (!el.checkVisibility || el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))

  const rows = [...document.querySelectorAll<HTMLElement>('.' + route + '-list .interaction-item')].filter(visible)

  if (!rows.length) {
    const empty = '.' + route + '-empty .message-empty' + (route === 'at' ? ',.at-emtpy .message-empty' : '')

    return [...document.querySelectorAll<HTMLElement>(empty)].some(visible) ? [] : null
  }

  const items = new Map<string, Notice>()

  for (const row of rows) {
    const field = (name: string) =>
      [...row.querySelectorAll<HTMLElement>('.interaction-item__' + name)]
        .filter(visible)
        .map(el => (el.innerText || el.textContent || '').trim())
        .filter(Boolean)
        .join('、')

    const action = field('action')
    const label = field('time')
    const now = new Date()

    const date = label
      .replace(/^今天/, [now.getFullYear(), now.getMonth() + 1, now.getDate()].join('-'))
      .match(/^(\d{4})[年-](\d{1,2})[月-](\d{1,2})日?\s+(\d{2}:\d{2})$/)

    if (!action || !date) {
      continue
    }

    const absolute = date[1] + '-' + date[2].padStart(2, '0') + '-' + date[3].padStart(2, '0') + ' ' + date[4]

    const authors = [...row.querySelectorAll<HTMLAnchorElement>('a.interaction-item__uname[href]')]
      .filter(el => visible(el) && el.origin === 'https://space.bilibili.com' && /^\/\d+\/?$/.test(el.pathname))
      .map(el => el.pathname.split('/')[1])

    const native = row.dataset.notificationId || row.dataset.id

    if (!native && !authors.length) {
      continue
    }

    const content = [action, field('msg'), field('reference')].filter(Boolean).join(' · ')
    const text = [field('uname'), content].filter(Boolean).join(' · ').slice(0, 2000)
    // Vue list keys are not DOM attributes. Keep today's and tomorrow's reads of one notice identical.
    const id = JSON.stringify(native ? [route, native] : [route, authors, absolute, content])
    const msg = field('msg')
    const target = route === 'reply' && native && msg ? {native, tab:route, comment:msg} : {}
    items.set(id, { id, text, time_label: label, time_absolute: absolute, ...target })

    if (items.size >= 200) {
      break
    }
  }

  return items.size ? [...items.values()] : null
}

export async function receiveBilibili(
  execution: BrowserExecution,
  sources: string[],
  sleep: (ms: number) => Promise<unknown>,
  check: () => Promise<void>
) {
  const { guest } = execution
  const groups: Record<string, Notice[]> = {}

  for (const tab of tabs) {
    if (!sources.includes(tab.source)) {
      continue
    }

    const start = guest.getURL()
    const view = await execution.wait(() => inspect(guest, { kind: 'inbox', url: start }), 5000, true, '检查当前页面')

    if (view.privatePage) {
      throw Error('当前页有敏感输入，请在平台处理')
    }

    await check()
    current(guest, start)
    const target = center + '/#/' + tab.route
    await navigateGuest(guest, target, sleep, execution)
    const items = await readTab(guest, tab, execution, sleep, check)
    groups[tab.source] = [...(groups[tab.source] ?? []), ...items].slice(0, 200)
  }

  if (!Object.keys(groups).length) {
    throw Error('B 站消息中心未提供新增关注栏目，请选择评论和 @ 或赞和收藏')
  }

  return groups
}

async function readTab(
  guest: Guest,
  tab: (typeof tabs)[number],
  execution: BrowserExecution,
  sleep: (ms: number) => Promise<unknown>,
  check: () => Promise<void>
) {
  const script = '(' + bilibiliRows.toString() + ')(' + JSON.stringify(tab.route) + ')'
  let previous = ''
  let verified = false

  const sample = async () => {
    if (guest.isLoadingMainFrame?.()) {
      return null
    }

    current(guest, center + '/#/' + tab.route)

    if (!verified) {
      const login = await execution.wait(() => readSiteLogin(guest, 'bilibili', center), 5000, true, '确认 B 站账号')

      if (login.state === 'unknown') {
        return null
      }

      await check()
      verified = true
    }

    const items: Notice[] | null = await execution.wait(() => guest.executeJavaScript(script), 5000, true, tab.label)
    const value = JSON.stringify(items)
    const stable = items && value === previous
    previous = value

    if (!stable) {
      return null
    }

    await check()
    current(guest, center + '/#/' + tab.route)

    return items
  }

  const items = await waitForRead(sample, Boolean, 10000, true, sleep, execution, 'bilibili-' + tab.route)

  if (items) {
    return items
  }

  if (!verified) {
    throw Error('未能确认 B 站消息中心的登录账号，请检查登录')
  }

  throw Error('未能核实 B 站「' + tab.label + '」列表，请检查该栏目是否加载完成')
}
