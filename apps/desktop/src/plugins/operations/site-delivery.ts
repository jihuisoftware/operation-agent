import { type BrowserExecution, BrowserExecutionError } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { waitForRead } from './browser-wait'
import { siteReplyPlatform } from './command-intent'
import { inspectLoginPage } from './login-page'
import { inspectSiteLogin, notificationOrigin, readSiteLogin } from './site-login'
import type { Api } from './types'
import { consumeWrite } from './write-session'

export function replyPlatform(value: unknown) {
  if (!siteReplyPlatform(value)) {
    throw Error('未登记的回复平台')
  }

  return value
}

interface Target {
  url: string
  site: string
  native: string
  comment: string
  account: string
  text: string
}

interface Proof {
  native: string
  author: string
  reply_id: string
  text: string
}

type Phase = 'locate' | 'expand' | 'commit' | 'verify'
type Result = 'ready' | 'open' | 'waiting' | 'sent' | Proof

// The submit script contains only the approved literal text. Authorization credentials stay in Desktop.
export async function siteReplyPage(
  target: Target,
  phase: Phase,
  expires: number,
  login: typeof inspectLoginPage,
  custom: typeof inspectSiteLogin
): Promise<Result> {
  const { account, site, native, comment, text } = target

  const fail = () => {
    throw Error('无法唯一核实原评论、回复区或本人账号，已停止操作')
  }

  const rendered = (el: HTMLElement) =>
    el.getClientRects().length > 0 &&
    (!el.checkVisibility || el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))

  const visible = (el: HTMLElement) =>
    rendered(el) &&
    !el.closest(
      '[hidden],[inert],[aria-hidden=true],[data-private],[data-type=dm],.private-message,.conversation,[role=dialog],.chat-list'
    )

  const all = (root: ParentNode, selector: string) => [...root.querySelectorAll<HTMLElement>(selector)].filter(visible)
  const value = (node: HTMLElement) => (node.innerText || node.textContent || '').trim()

  function current() {
    if (
      location.protocol !== 'https:' ||
      location.href !== target.url ||
      Date.now() >= expires ||
      [
        ...document.querySelectorAll<HTMLElement>(
          'input[type=password],[autocomplete=one-time-code],iframe[title*=captcha i],[role=dialog],dialog,[data-captcha]'
        )
      ].some(rendered)
    ) {
      fail()
    }
  }

  async function identity() {
    current()
    const actor = site.startsWith('manual-') ? await custom(location.origin, site) : login(site)

    if (actor.state !== 'logged_in' || actor.account_id !== account || !account || account.startsWith('web-')) {
      fail()
    }

    current()
  }

  function original() {
    const selector =
      site === 'bilibili'
        ? '.reply-list .interaction-item'
        : site === 'weibo'
          ? '[data-notification-id],[data-comment-id],[data-message-id]'
          : '[data-notification-id]'

    const rows = all(document, selector).filter(
      row => (row.dataset.notificationId || row.dataset.commentId || row.dataset.messageId || row.dataset.id) === native
    )

    if (rows.length !== 1) {
      return fail()
    }

    const row = rows[0]
    const parts = all(row, '[data-comment-text],.comment-content,.CommentItem_text,.interaction-item__msg')

    if (
      row.querySelector('[data-notification-id],[data-comment-id],.private-message,[data-private]') ||
      parts.length !== 1 ||
      value(parts[0]) !== comment ||
      parts[0].closest('[data-reply-id]') ||
      /私信|私聊|验证码|安全验证/.test(value(row))
    ) {
      return fail()
    }

    return row
  }

  function proof(row: HTMLElement) {
    const mine = all(row, '[data-reply-id][data-author-id]').filter(el => el.dataset.authorId === account)

    if (!mine.length) {
      if (all(row, '[data-self-reply],.my-reply').length) {
        fail()
      }

      return null
    }

    if (mine.length !== 1) {
      return fail()
    }

    const id = mine[0].dataset.replyId
    const body = all(mine[0], '[data-reply-text],.reply-text')

    if (!id || id === native || !/^[\w.-]{1,128}$/.test(id) || body.length !== 1 || value(body[0]) !== text) {
      return fail()
    }

    return { native, author: account, reply_id: id, text }
  }

  function controls(row: HTMLElement) {
    const buttons = all(row, 'button[type=button]').filter(
      el => !el.closest('form,[data-reply-id]') && !el.hasAttribute('form')
    )

    const inputs = all(row, 'textarea,input:not([type=hidden]),[contenteditable=true]')
    const entry = buttons.filter(el => el.getAttribute('aria-expanded') === 'false' && value(el) === '回复')

    if (!inputs.length && entry.length === 1 && !entry[0].matches(':disabled,[aria-disabled=true]')) {
      return { open: entry[0] }
    }

    const box = inputs[0]
    const submit = buttons.filter(el => /^(发送回复|回复|发送)$/.test(value(el)) && !el.hasAttribute('aria-expanded'))

    if (
      inputs.length !== 1 ||
      !(box instanceof HTMLTextAreaElement) ||
      box.matches(':disabled,[readonly],[form]') ||
      box.closest('form,[data-reply-id],[aria-disabled=true]') ||
      submit.length !== 1 ||
      !/^回复/.test(box.getAttribute('aria-label') || box.placeholder) ||
      (box.maxLength !== -1 && text.length > box.maxLength)
    ) {
      return fail()
    }

    return { box, send: submit[0] }
  }

  function hit(el: HTMLElement) {
    const rect = el.getBoundingClientRect()
    const top = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)

    if (!top || !el.contains(top)) {
      fail()
    }
  }

  await identity()
  const row = original()
  const receipt = proof(row)

  if (receipt) {
    return receipt
  }

  if (phase === 'verify') {
    return 'waiting'
  }

  const fields = controls(row)

  if (fields.open) {
    if (phase === 'locate') {
      return 'open'
    }

    if (phase !== 'expand') {
      return fail()
    }

    fields.open.scrollIntoView?.({ block: 'nearest' })
    hit(fields.open)
    fields.open.click()

    return 'waiting'
  }

  const { box, send } = fields

  if (!box || !send || box.value !== '') {
    return fail()
  }

  if (phase === 'locate') {
    box.scrollIntoView?.({ block: 'nearest' })
  }

  hit(box)
  hit(send)

  if (phase !== 'commit') {
    return 'ready'
  }

  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!
  setter.call(box, text)
  box.dispatchEvent(new Event('input', { bubbles: true }))
  await identity()
  const fresh = controls(original())

  if (fresh.box !== box || fresh.send !== send || box.value !== text || !row.isConnected || proof(row)) {
    return fail()
  }

  if (send.matches(':disabled') || send.closest('[aria-disabled=true]')) {
    return fail()
  }

  hit(send)
  current()
  send.click()

  return 'sent'
}

export async function deliverSiteReply(
  execution: BrowserExecution,
  api: Api,
  worker: string,
  sleep: (ms: number) => Promise<unknown>
) {
  try {
    return await execute(execution, api, worker, sleep)
  } catch (error) {
    if (error instanceof BrowserExecutionError) {
      throw error
    }

    throw new BrowserExecutionError('无法核对网页原评论、账号或回复区，请打开通知检查。', 'SITE_REPLY_UNVERIFIED')
  }
}

async function execute(execution: BrowserExecution, api: Api, worker: string, sleep: (ms: number) => Promise<unknown>) {
  const { command, guest } = execution
  const p = command.payload
  const site = replyPlatform(p.platform)
  const origin = site === 'bilibili' ? 'https://message.bilibili.com' : notificationOrigin(p.origin)
  const fixed = site === 'bilibili' ? origin + '/#/reply' : site === 'weibo' ? 'https://weibo.com/comment/inbox' : ''

  const check = async () => {
    execution.assert()

    const answer = await api<{ ok: boolean }>('/worker/message-review-check', {
      command_id: command.id,
      worker,
      submitting: false
    })

    if (!answer?.ok) {
      throw Error('回复授权已失效')
    }

    execution.assert()
  }

  if (!p.verify_only && !command.write_attempt) {
    throw Error('未协商写入许可，已停止发送')
  }

  await check()

  if (fixed && fixed !== guest.getURL()) {
    await navigateGuest(guest, fixed, sleep, execution)
  }

  const url = guest.getURL()

  if (new URL(url).origin !== origin || (fixed && url !== fixed)) {
    throw Error('请在当前平台打开原评论通知页')
  }

  const login = await readSiteLogin(guest, site, origin)

  if (login.state !== 'logged_in' || login.account_id !== p.account_id) {
    throw Error('无法核实原账号，请先检查登录')
  }

  const target: Target = {
    url,
    site,
    account: p.account_id,
    text: p.proposal.reply,
    native: p.site_delivery.native,
    comment: p.site_delivery.comment
  }

  const step = (phase: Phase, expires = command.expires) => {
    const args = [
      JSON.stringify(target),
      JSON.stringify(phase),
      expires * 1000,
      inspectLoginPage.toString(),
      inspectSiteLogin.toString()
    ]

    if (guest.getURL() !== url || guest.isLoadingMainFrame?.()) {
      throw Error('原网页已变化')
    }

    return execution.wait<Result>(
      () => guest.executeJavaScript('(' + siteReplyPage.toString() + ')(' + args.join(',') + ')'),
      10000,
      true,
      '核对原评论'
    )
  }

  const confirmed = (evidence: Proof) => ({
    state: 'confirmed',
    verified: { reply: '已核实本人回复编号与正文' },
    evidence
  })

  if (!p.verify_only) {
    let ready = await step('locate')

    if (ready === 'open') {
      await check()
      await step('expand')
      ready = await waitForRead(
        () => step('locate'),
        v => v !== 'open',
        5000,
        false,
        sleep,
        execution,
        false
      )
    }

    if (typeof ready === 'object') {
      return confirmed(ready)
    }

    if (ready !== 'ready') {
      throw Error('没有可核实的回复输入框')
    }

    await check()
    await execution.submission()
    const expires = await consumeWrite(execution, api, worker, 'reply')

    if (!expires) {
      throw Error('没有取得本次发送许可')
    }

    await step('commit', expires)
  }

  const proof = await waitForRead(
    () => step('verify'),
    v => typeof v === 'object',
    8000,
    true,
    sleep,
    execution,
    false
  )

  await check()

  return typeof proof === 'object' ? confirmed(proof) : { state: 'unknown', error: '本人回复尚未核实，请勿重复发送' }
}
