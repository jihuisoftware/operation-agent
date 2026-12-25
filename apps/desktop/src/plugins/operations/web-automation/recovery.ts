import type { BrowserExecution } from '../browser-execution'
import { resolveCommandIntent } from '../command-intent'
import { readSiteLogin } from '../site-login'
import type { Api, Guest, OperationsState } from '../types'

import type { Surface } from './controls'
import { resolveWithFallback } from './fallback'
import { current, digest, inspect } from './surface'

const actions = { wait: '等待页面加载', scroll: '向下滚动一屏', menu: '悬停导航菜单' }
type Action = keyof typeof actions
type Check = () => Promise<void>
type Sleep = (ms: number) => Promise<unknown>
export type RecoveryReceipt = ((ok: boolean) => Promise<void>) & { learned: boolean }
const delay: Sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

// Runs inside the guest. No model-provided selectors, coordinates, clicks, typing or navigation.
function adjustment(url: string, action?: Action) {
  if (location.href !== url || location.protocol !== 'https:') {
    throw Error('恢复期间网页已变化')
  }

  const menus = [
    ...document.querySelectorAll<HTMLElement>(
      'header [aria-haspopup=menu],nav [aria-haspopup=menu],[role=navigation] [aria-haspopup=menu],header button,nav button'
    )
  ].filter(
    el =>
      !el.closest('form,article,[hidden],[inert],[aria-hidden=true],[aria-expanded=true]') &&
      /^(更多|菜单|头像|我的|个人中心|消息|通知)$/.test(
        (el.getAttribute('aria-label') || el.textContent || '').trim()
      ) &&
      el.getClientRects().length
  )

  const root = document.scrollingElement
  const scroll = Boolean(root && root.scrollHeight > root.clientHeight + root.scrollTop + 2)
  let point: number[] | undefined

  if (menus.length === 1) {
    const rect = menus[0].getBoundingClientRect()
    const x = rect.left + rect.width / 2
    const y = rect.top + rect.height / 2

    if (menus[0].contains(document.elementFromPoint(x, y))) {
      point = [x, y]
    }
  }

  if (action === 'scroll' && scroll) {
    window.scrollBy(0, Math.max(1, Math.floor(innerHeight * 0.75)))
  }

  return { scroll, point }
}

function options(guest: Guest, url: string, action?: Action): Promise<ReturnType<typeof adjustment>> {
  return guest.executeJavaScript(
    '(' + adjustment.toString() + ')(' + JSON.stringify(url) + ',' + JSON.stringify(action) + ')'
  )
}

async function availableActions(guest: Guest, url: string, limited: boolean) {
  const allowed: Action[] = ['wait']

  if (!limited) {
    const { scroll, point } = await options(guest, url)

    if (scroll) {
      allowed.push('scroll')
    }

    if (point) {
      allowed.push('menu')
    }
  }

  return allowed
}

function blocked(view: Surface) {
  return view.privatePage || view.login === 'verification' || view.loginPage
}

export async function applyHint(guest: Guest, url: string, hint: string | undefined, check: Check, sleep = delay) {
  if (hint !== 'menu' && hint !== 'scroll' && hint !== 'wait') {
    return false
  }

  await check()
  current(guest, url)
  const view = await inspect(guest, { kind: 'links', url })

  if (blocked(view)) {
    return false
  }

  if (hint !== 'wait') {
    const { scroll, point } = await options(guest, url, hint)
    current(guest, url)

    if (hint === 'menu') {
      const zoom = guest.getZoomFactor()

      if (!point || !Number.isFinite(zoom) || zoom <= 0) {
        return false
      }

      await guest.sendInputEvent({ type: 'mouseMove', x: Math.round(point[0] * zoom), y: Math.round(point[1] * zoom) })
    } else if (!scroll) {
      return false
    }
  }

  await sleep(500)
  await check()
  current(guest, url)

  return true
}

function notificationList(site: string, page: URL, phase: string) {
  if (site === 'bilibili') {
    return phase.startsWith('bilibili-') && /^https:\/\/message\.bilibili\.com\/#\/(reply|at|love)$/.test(page.href)
  }

  if (site === 'xiaohongshu') {
    return page.origin === 'https://www.xiaohongshu.com' && page.pathname === '/notification'
  }

  if (site === 'zhihu') {
    return page.pathname === '/notifications'
  }

  if (site === 'weibo') {
    return /^\/(?:at\/weibo|comment\/inbox|like\/inbox)\/?$/.test(page.pathname)
  }

  // Custom sites may host conversations alongside public lists. Never infer screenshot consent from a URL fragment.
  return false
}

function belongs(site: string, origin: string, registered?: string) {
  const allowed: Record<string, string[]> = {
    xiaohongshu: ['https://www.xiaohongshu.com', 'https://creator.xiaohongshu.com'],
    weibo: ['https://weibo.com', 'https://www.weibo.com'],
    zhihu: ['https://www.zhihu.com'],
    bilibili: ['https://www.bilibili.com', 'https://message.bilibili.com']
  }

  return allowed[site]?.includes(origin) ?? origin === registered
}

// This layer can change the viewport and wait. Only the original, locally bound reader
// decides whether the requested evidence appeared. It never receives a write callback.
export class PageRecovery {
  private attempts = new Set<string>()
  constructor(
    private execution: BrowserExecution,
    private api: Api,
    private worker: string,
    private site: string
  ) {}

  private async check(url: string) {
    const { command, guest } = this.execution
    this.execution.assert()
    const state = await this.api<OperationsState>('/policy')
    this.execution.block(state.execution_block)
    this.execution.assert()
    current(guest, url)

    if (
      state.web_held ||
      state.version !== command.payload.policy_version ||
      state.policy.publish_method !== 'hybrid' ||
      !state.policy.enabled ||
      state.policy.paused ||
      (state.run_epoch !== undefined && state.run_epoch !== command.payload.run_epoch)
    ) {
      throw Error('网页操作方式、计划或接管状态已变化')
    }

    return state.policy.web_visual_controls === true
  }

  async read<T>(phase: string, read: () => Promise<T>, ready: (value: T) => boolean, sleep = delay): Promise<T> {
    let result = await read()

    for (let attempt = 0; attempt < 2 && !ready(result); attempt++) {
      const finish = await this.begin(phase, sleep)

      if (!finish) {
        break
      }

      let verified = false

      try {
        result = await read()
        verified = ready(result)
      } finally {
        await finish(verified)
      }

      if (!finish.learned) {
        break
      }
    }

    return result
  }

  private claim(phase: string) {
    const { command, guest } = this.execution
    const intent = resolveCommandIntent(command)
    const url = guest.getURL()
    this.execution.assert()

    if (!intent || !URL.canParse(url) || guest.isLoadingMainFrame?.() || !guest.isConnected) {
      return
    }

    const page = new URL(url)
    const key = [phase, url].join('|')

    if (
      page.protocol !== 'https:' ||
      !belongs(this.site, page.origin, command.payload.site_origin) ||
      this.attempts.has(key) ||
      this.execution.remainingMs() < 2000
    ) {
      return
    }

    this.attempts.add(key)

    return { key, page, intent, url }
  }

  async begin(phase: string, sleep = delay): Promise<RecoveryReceipt | undefined> {
    const scopeInfo = this.claim(phase)

    if (!scopeInfo) {
      return
    }

    const { command, guest } = this.execution
    const { key, page, intent, url } = scopeInfo
    const visual = await this.check(url)

    const read = () => inspect(guest, { url, kind: 'links' })
    const view = await read()

    if (blocked(view) || view.login === 'logged_out') {
      return
    }

    const limited =
      this.execution.dispatchState === 'submission_started' ||
      command.payload.kind === 'dm' ||
      intent.name.startsWith('direct_messages.')

    const allowed = await availableActions(guest, url, limited)

    const choices = await Promise.all(
      allowed.map(async action => ({
        name: actions[action],
        role: 'button',
        key: await digest(['recover', action])
      }))
    )

    const scope = [
      this.site,
      intent.name,
      phase,
      command.payload.expected_identity || command.payload.account_id,
      page.origin,
      page.pathname,
      page.hash,
      limited
    ]

    const binding = {
      command_id: command.id,
      worker: this.worker,
      task: 'recovery',
      site: this.site,
      version: command.payload.policy_version,
      key: await digest(scope)
    }

    current(guest, url)
    const expected = command.payload.expected_identity || command.payload.account_id

    let canCapture =
      visual &&
      !limited &&
      !!expected &&
      intent.name === 'notifications.read' &&
      notificationList(this.site, page, phase)

    if (canCapture) {
      const login = await readSiteLogin(guest, this.site, page.origin)
      canCapture = login.state === 'logged_in' && login.account_id === expected
    }

    const protect = async () => {
      const stillAllowed = await this.check(url)

      if (canCapture && !stillAllowed) {
        throw Error('截图授权已变化')
      }

      if (canCapture) {
        const login = await readSiteLogin(guest, this.site, page.origin)

        if (login.state !== 'logged_in' || login.account_id !== expected) {
          throw Error('通知账号已变化')
        }
      }
    }

    const answer = await resolveWithFallback({
      api: this.api,
      guest,
      snapshot: view,
      read,
      check: protect,
      visual: canCapture,
      body: {
        ...binding,
        choices,
        local: -1,
        ask: true,
        summary: limited ? {} : { ...view.counts, landmarks: view.landmarks }
      }
    })

    this.execution.assert()
    current(guest, url)
    const action = allowed[answer.index]

    if (!action || !Number.isInteger(answer.index) || !answer.ticket) {
      return
    }

    const finish = this.receipt(binding, answer.ticket, url, key, answer.method === 'memory')

    if (!(await applyHint(guest, url, action, protect, sleep))) {
      await finish(false)

      return
    }

    return finish
  }

  private receipt(binding: Record<string, unknown>, ticket: string, url: string, key: string, learned: boolean) {
    const { guest } = this.execution

    const finish = async (ok: boolean) => {
      this.execution.assert()

      try {
        const same = guest.getURL() === url && guest.isConnected

        const response = await this.api<{ saved: boolean }>('/worker/web-observe', {
          ...binding,
          ticket,
          ok: ok && same
        })

        if (!ok && same && learned && response?.saved) {
          this.attempts.delete(key)
        }
      } catch {
        this.execution.assert()
      }
    }

    return Object.assign(finish, { learned })
  }
}
