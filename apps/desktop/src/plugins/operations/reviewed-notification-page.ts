import type { readNotificationRow } from './notification-row'

export interface ReviewTarget {
  platform: 'zhihu' | 'xiaohongshu'
  account: string
  source: 'reply' | 'follow'
  target: string
  key?: string
  post?: string
  aliases?: string[]
  reply: string
}
export type ReviewAction = 'like' | 'reply' | 'follow'
export type ReviewPhase = 'observe' | 'verify' | 'prepare' | 'commit'

// Serialized into the platform page. Every mutation re-locates a unique notification.
export async function reviewedRow(
  task: ReviewTarget,
  action: ReviewAction,
  phase: ReviewPhase,
  readXhs: typeof readNotificationRow,
  getIdentity: () => string
) {
  const zhihu = task.platform === 'zhihu'
  const origin = zhihu ? 'https://www.zhihu.com' : 'https://www.xiaohongshu.com'

  if (
    location.origin !== origin ||
    location.pathname !== (zhihu ? '/notifications' : '/notification') ||
    getIdentity() !== task.account
  )
    {throw new Error('通知网页或登录账号已变化')}

  const visible = (el: Element) => el.getClientRects().length > 0 && !el.closest('[hidden],[aria-hidden="true"]')
  const text = (el: Element) => (el.textContent || '').trim()

  const xhsKey = (row: HTMLElement) => {
    const item = readXhs(row, task.source)

    if (task.post && (item?.note_id !== task.post || item?.comment_id !== task.target)) {return undefined}

    return item?.id
  }

  async function locateRow() {
    const rows = [
      ...document.querySelectorAll<HTMLElement>(zhihu ? '.NotificationList-Item' : '.tabs-content-container .container')
    ].filter(visible)

    const matches: HTMLElement[] = []

    const hash = async (s: string) =>
      [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s)))]
        .map(b => b.toString(16).padStart(2, '0'))
        .join('')

    for (const row of rows) {
      let key: string | undefined

      if (zhihu) {
        const urls = [...row.querySelectorAll<HTMLAnchorElement>('a[href]')]
          .map(a => new URL(a.href))
          .filter(u => u.origin === origin)
          .map(u => u.pathname)

        const clock = row.querySelector(
          'time,.NotificationList-ItemTime,.NotificationItem-time,.NotificationItem-Time,.NotificationList-ItemMeta [title]'
        )

        const content = (row.innerText || row.textContent || '').trim()
        key =
          row.dataset.notificationId ||
          row.dataset.id ||
          JSON.stringify([urls, clock ? content.replace(text(clock), '').trim() : content])
      } else {
        key = xhsKey(row)
      }

      if (!key) {continue}
      const alias = !zhihu && task.source === 'reply' && task.aliases?.includes(key)

      if (task.key ? key === task.key || alias : key === task.target) {
        matches.push(row)

        continue
      }

      if (task.key) {continue}

      const legacy = zhihu
        ? await hash(
            ('[' + JSON.stringify(task.account) + ', ' + JSON.stringify(key) + ']').replace(
              /[\u0080-\uffff]/g,
              c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0')
            )
          )
        : key.startsWith('[')
          ? 'notification:' + (await hash(key))
          : key

      if (legacy === task.target) {matches.push(row)}
    }

    if (matches.length !== 1 || !matches[0].isConnected || getIdentity() !== task.account)
      {throw new Error('未能唯一定位原通知及账号')}

    return matches[0]
  }

  const root = await locateRow()

  // A controlled input can synchronously recycle a notification row before the click.
  function checkPost() {
    if (zhihu || !task.post) { return }

    const matches = [...document.querySelectorAll<HTMLElement>('.tabs-content-container .container')]
      .filter(row => visible(row) && xhsKey(row) === task.target)

    if (matches.length !== 1 || matches[0] !== root || getIdentity() !== task.account) {
      throw new Error('评论或笔记目标已变化，已停止操作')
    }
  }

  checkPost()

  const controls = [
    ...root.querySelectorAll<HTMLElement>(
      'button,[role="button"],.follow-button,.like-btn,.like-button,.reply-btn,.reply-button,.send-btn,.actions .action-reply,.actions .action-like'
    )
  ].filter(visible)

  const label = (el: HTMLElement) => el.getAttribute('aria-label') || text(el)
  const find = (re: RegExp) => controls.filter(el => re.test(label(el)))

  const unique = (els: HTMLElement[]) => {
    if (els.length !== 1 || els[0].matches(':disabled,[aria-disabled="true"]'))
      {throw new Error('原通知内缺少唯一且可用的操作按钮')}

    return els[0]
  }

  function reply() {
    const sent = [...root.querySelectorAll<HTMLElement>('[data-author-id],.my-reply,.self-reply')]
      .filter(visible)
      .some(
        el => (el.dataset.authorId === task.account || el.matches('.my-reply,.self-reply')) && text(el) === task.reply
      )

    if (phase === 'verify' && !sent) {return null}

    if (sent || phase === 'observe') {return sent}

    const editor = () =>
      unique(
        [...root.querySelectorAll<HTMLElement>('textarea,[contenteditable="true"],input[placeholder*="回复"]')].filter(
          visible
        )
      )

    if (phase === 'prepare') {
      unique(find(/^(回复|回复评论)$/)).click()

      return false
    }

    const field = editor()

    if (field instanceof HTMLTextAreaElement || field instanceof HTMLInputElement) {
      const proto = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
      Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(field, task.reply)
    } else {
      field.textContent = task.reply
    }

    field.dispatchEvent(new Event('input', { bubbles: true }))

    if (!field.isConnected || !root.contains(field) || getIdentity() !== task.account) {throw new Error('回复目标已变化')}

    const send = unique(
      [...root.querySelectorAll<HTMLElement>('button,[role="button"],.send-btn')].filter(
        el => visible(el) && /^(发送|发布回复|提交回复)$/.test(label(el))
      )
    )

    const value =
      field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement ? field.value : field.textContent

    if (value !== task.reply) {throw new Error('输入框内容与已审核回复不一致')}

    // Bind a newly displayed, explicit platform success receipt to this exact send.
    const alerts = () =>
      [...document.querySelectorAll('[role="status"],[role="alert"],.reds-toast,.Toast-message')].filter(visible)

    const success = (el: Element) => /^(回复成功|评论成功|回复已发送)$/.test(text(el))
    const previous = new Set(alerts().filter(success))
    checkPost()
    send.click()

    return new Promise<boolean>(resolve => {
      const check = () => {
        if (location.origin === origin && alerts().some(el => !previous.has(el) && success(el))) {finish(true)}
      }

      const observer = new MutationObserver(check)

      const finish = (value: boolean) => {
        observer.disconnect()
        clearTimeout(timer)
        resolve(value)
      }

      const timer = setTimeout(() => finish(false), 2500)
      observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true })
      check()
    })
  }

  if (action === 'reply') {return reply()}

  function toggle() {
    const positive = action === 'like' ? /^(已赞|已点赞|取消点赞)$/ : /^(已关注|互相关注|已互关)$/

    const candidates =
      action === 'like'
        ? controls.filter(
            el =>
              /^(点赞|赞|赞同|已赞|已点赞|取消点赞)$/.test(label(el)) ||
              el.matches('.like-btn,.like-button,.action-like')
          )
        : find(/^(回关|关注|关注他|关注她|已关注|互相关注|已互关)$/)

    const control = unique(candidates)
    const symbol = control.querySelector('.like-icon use')
    const href = symbol?.getAttribute('href') || symbol?.getAttribute('xlink:href') || ''
    const xhsLike = !zhihu && action === 'like' && control.matches('.action-like')

    const confirmed =
      (xhsLike && href.endsWith('#liked')) ||
      positive.test(label(control)) ||
      (action === 'like' && control.getAttribute('aria-pressed') === 'true')

    const negative = action === 'follow'
      ? /^(回关|关注|关注他|关注她)$/.test(label(control))
      : /^(点赞|赞|赞同)$/.test(label(control)) || control.getAttribute('aria-pressed') === 'false' ||
        (xhsLike && href.endsWith('#like_b'))

    if (phase === 'verify' && !confirmed && !negative) {return null}

    if (phase === 'commit' && !confirmed) {
      if (!negative) {throw new Error('无法确认当前操作状态')}
      const wrapper = xhsLike ? symbol?.closest<HTMLElement>('.like-wrapper') : null
      const button = wrapper && control.contains(wrapper) ? wrapper : control
      unique([button]).click()
    }

    return confirmed
  }

  return toggle()
}
