import { receiveBilibili } from './bilibili-notifications'
import type { BrowserExecution } from './browser-execution'
import { waitForRead } from './browser-wait'
import { notificationOrigin, readSiteLogin } from './site-login'
import type { Api, BrowserCommand, Guest } from './types'
import { labels, matchIndex, mouse } from './web-automation/engine'
import { current, inspect } from './web-automation/surface'

interface Item {
  id: string
  text: string
  time_label: string
  time_absolute?: string
  native?: string
  comment?: string
}
type Groups = Record<string, Item[]>

// Runs in the embedded page. Never return a feed, conversation or private message to the inbox.
export function siteRows(origin: string, sources: string[]) {
  if (location.origin !== origin || location.protocol !== 'https:') {throw Error('平台地址已变化')}

  const visible = (node: HTMLElement) =>
    node.getClientRects().length &&
    !node.closest(
      '[hidden],[inert],[aria-hidden=true],form,article,[role=feed],.chat-list,.conversation,.chat-container,.private-message,[data-private],[data-type=dm],[data-type=private],[data-notification-type=dm]'
    ) &&
    (!node.checkVisibility || node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))

  const all = (selector: string) => [...document.querySelectorAll<HTMLElement>(selector)].filter(visible)

  const classify = (kind: string) => {
    if (/私信|私聊|通知设置|对话|验证码|登录|安全验证|支付|订单/.test(kind)) {return ''}

    if (/^(reply|comment|mention|at)$|评论|回复了|提到你|@了你|提及你/i.test(kind)) {return 'reply'}

    if (/^(reaction|like|favorite|collect)$|赞了|点赞|赞同|收藏了|收到的赞|赞我的|赞和收藏/i.test(kind))
      {return 'reaction'}

    if (/^(follow|follower|fan)$|关注了你|新增关注|新粉丝|关注我的|新增粉丝/i.test(kind)) {return 'follow'}

    return ''
  }

  const region =
    '[data-notification-list],.notification-list,.notifications,.notice-list,.notification-center,.interaction-list,[role=region][aria-label*=通知],.reply-list,.like-list,.at-list'

  const roots = all(region)

  const active = all('[role=tab][aria-selected=true],.notification-tabs .active,.notice-tabs .active').filter(n =>
    n.closest(region)
  )

  const kind = active.length === 1 ? classify((active[0].innerText || active[0].textContent || '').trim()) : ''
  const groups: Groups = {}

  const items = all(
    '[data-notification-id],.notification-item,.notice-item,.interaction-item,.reply-item,.like-item,.at-item,li,[role=listitem],.message-item'
  )

  function readItem(el: HTMLElement) {
    if (!el.hasAttribute('data-notification-id') && !el.closest(region)) {return}

    if (
      el.closest('nav,[role=tablist],header,[role=menu]') ||
      el.querySelector('[data-notification-id],.notification-item,.notice-item,[data-private],.private-message')
    )
      {return}

    const text = (el.innerText || el.textContent || '').trim()

    if (!text || /私信|私聊|验证码|安全验证|支付密码|发来一条消息/.test(text)) {return}
    const type = el.dataset.notificationType || el.dataset.type || ''

    if (/private|direct|chat|system|^dm$/i.test(type)) {return}
    const source = classify(type) || kind || classify(text)

    if (!source || !sources.includes(source)) {return}
    addItem(el, source, text)
  }

  function addItem(el: HTMLElement, source: string, text: string) {
    const time = el.querySelector('time')
    const native = el.dataset.notificationId || el.dataset.id || el.dataset.messageId

    const links = [...el.querySelectorAll<HTMLAnchorElement>('a[href]')]
      .filter(a => a.origin === origin)
      .map(a => a.pathname)

    if (!native && (!links.length || !time?.dateTime)) {return}
    const id = native || JSON.stringify([links, time?.dateTime, text.replace(time?.textContent || '', '')])
    const comments = [...el.querySelectorAll<HTMLElement>('[data-comment-text],.comment-content')].filter(visible)
    const comment = comments.length === 1 ? (comments[0].innerText || comments[0].textContent || '').trim() : ''
    const entries = (groups[source] ??= [])

    if (entries.length < 200 && !entries.some(row => row.id === id))
      {entries.push({
        id,
        ...(source === 'reply' && el.dataset.notificationId && comment ? {native, comment} : {}),
        text: text.slice(0, 2000),
        time_label: time?.textContent || '',
        time_absolute: time?.dateTime || undefined
      })}
  }

  for (const el of items) {readItem(el)}

  const empty = all('.empty,.empty-state,[data-empty]').filter(
    n => n.closest(region) && /暂无|没有收到|还没有/.test(n.textContent || '')
  )

  if (kind && sources.includes(kind) && empty.length && items.every(n => !n.closest(region))) {groups[kind] = []}

  return { groups, inside: roots.length > 0 || Object.keys(groups).length > 0 }
}

export async function receiveSite(
  command: BrowserCommand,
  guest: Guest,
  api: Api,
  execution: BrowserExecution,
  sleep: (ms: number) => Promise<unknown>,
  worker: string
) {
  const { platform, notification_sources: sources, expected_identity: expected } = command.payload
  const origin = notificationOrigin(command.payload.site_origin)

  if (!Array.isArray(sources) || !sources.length || sources.some(s => !['reply', 'reaction', 'follow'].includes(s)))
    {throw Error('未授权通知栏目')}

  function pageOrigin() {
    const now = new URL(guest.getURL()).origin

    if (platform === 'bilibili' && origin === 'https://www.bilibili.com' && now === 'https://message.bilibili.com')
      {return now}

    if (now !== origin) {throw Error('网页已离开目标平台')}

    return origin
  }

  const login = () => execution.wait(() => readSiteLogin(guest, platform, pageOrigin()), 5000, true, '核实平台登录')

  const first = execution.strategy
    ? await waitForRead(login, value => value.state !== 'unknown', 10000, true, sleep, execution, 'login')
    : await login()

  const identity = first.account_id

  if (!identity || first.state !== 'logged_in' || (expected && expected !== identity))
    {throw Error('未能确认本人账号，请在运营平台打开并检查登录')}

  const check = async () => {
    execution.assert()

    const result = await execution.wait(
      () => api<{ ok: boolean }>('/worker/site-check', { worker, id: command.id, platform, identity }),
      15000,
      false,
      '核对平台与接收范围'
    )

    if (!result?.ok) {throw Error('平台任务已失效')}
    const now = await login()

    if (now.state !== 'logged_in' || now.account_id !== identity) {throw Error('登录账号发生变化，已停止收件')}
  }

  const choose = async (task: string, kind: 'inbox' | 'inbox-tab') => {
    await check()

    if (execution.strategy) {return execution.strategy.recover(task, kind, identity, check)}
    const request = { kind, url: guest.getURL() }
    const view = await inspect(guest, request)

    if (view.privatePage) {throw Error('当前页有敏感输入，请在平台处理')}
    const target = view.controls[matchIndex(view.controls, task, labels[task][0])]

    if (!target || target.selected) {return null}
    await check()
    current(guest, request.url)

    if (target.role === 'link') {await inspect(guest, { ...request, target, action: 'open' })}
    else {await mouse(guest, request, target, check)}

    return target.name
  }

  const rows = () =>
    execution.wait(
      () =>
        guest.executeJavaScript(
          '(' + siteRows.toString() + ')(' + JSON.stringify(pageOrigin()) + ',' + JSON.stringify(sources) + ')'
        ) as Promise<ReturnType<typeof siteRows>>,
      10000,
      true,
      '读取平台通知区'
    )

  async function stable(want?: string) {
    let previous = ''

    const sampleRows = async () => {
      if (guest.isLoadingMainFrame?.()) {return null}
      const sample = await rows()
      const value = JSON.stringify(sample)
      const ready = want ? sample.groups[want] : sample.inside
      const stable = ready && value === previous
      previous = value

      if (!stable) {return null}
      await check()

      return sample.groups
    }

    return waitForRead(sampleRows, Boolean, 6000, true, sleep, execution, want || 'notifications')
  }

  await check()

  if (platform === 'bilibili' && origin === 'https://www.bilibili.com') {
    const groups = await receiveBilibili(execution, sources, sleep, check)

    return { notification_platform: platform, platform_identity: identity, groups }
  }

  const initial = await rows()

  if (!initial.inside && !(await choose('notifications', 'inbox')))
    {throw Error('未识别通知入口，请先在该平台打开互动通知页再接收')}

  const groups = await stable()

  if (!groups) {
    await execution.strategy?.verify('notifications', false)
    throw Error('未能核实平台通知列表，请在运营画面检查通知页')
  }

  for (const source of sources) {
    if (groups[source] || !(await choose(source, 'inbox-tab'))) {continue}
    const next = await stable(source)
    await execution.strategy?.verify(source, Boolean(next?.[source]))

    if (next?.[source]) {groups[source] = next[source]}
  }

  await check()
  await execution.strategy?.verify('notifications', Object.keys(groups).length > 0)

  if (!Object.keys(groups).length) {throw Error('未核实通知类型或稳定编号，未导入页面内容')}

  return { notification_platform: platform, platform_identity: identity, groups }
}
