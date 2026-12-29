import { waitForDocument } from './browser-document'
import { type BrowserExecution, evidenceDeadline } from './browser-execution'
import { PAGE_LOAD_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import type { Guest } from './types'

function noteIdentity(url: URL) {
  if (url.origin !== 'https://www.xiaohongshu.com') { return undefined }

  return url.pathname.match(/^\/(?:explore|search_result|discovery\/item|user\/profile\/[^/]+)\/([a-f\d]{24})\/?$/i)?.[1].toLowerCase()
}

function matchesDocument(actual: string, target: URL) {
  if (!URL.canParse(actual)) { return false }
  const current = new URL(actual)

  if (current.origin !== target.origin) { return false }

  // A same-origin login/error redirect must reach the login inspector, not masquerade as a load timeout.
  if (/^\/(login|404)(\/|$)/.test(current.pathname)) { return true }

  // Canonical note redirects can replace tracking/security parameters. The note
  // identity must survive; account and content checks still run after navigation.
  const note = noteIdentity(target)

  if (note && note === noteIdentity(current)) { return true }

  return current.pathname.replace(/\/$/, '') === target.pathname.replace(/\/$/, '') &&
    [...target.searchParams].every(([key, value]) => current.searchParams.getAll(key).includes(value))
}

function searchDowngrade(actual: string, target: URL) {
  if (target.origin !== 'https://www.xiaohongshu.com' || target.pathname !== '/search_result/' || !URL.canParse(actual)) {
    return false
  }

  const url = new URL(actual)

  return url.origin === 'http://www.xiaohongshu.com' && /^\/search_result\/?$/.test(url.pathname)
}

function loadError(event: Event, target: URL) {
  const detail = event as Event & { errorCode: number; errorDescription?: string; isMainFrame: boolean; validatedURL?: string }

  if (!detail.isMainFrame || detail.errorCode === -3) { return }

  const reason = detail.errorDescription?.trim() || '浏览器未提供错误描述'
  const code = Number.isInteger(detail.errorCode) ? '（' + detail.errorCode + '）' : ''

  return new BrowserReadinessError(searchDowngrade(detail.validatedURL || '', target)
    ? '小红书搜索跳转到非 HTTPS 页面，已停止读取' + code
    : '网页加载失败' + code + '：' + reason, 'PAGE_UNAVAILABLE')
}

/** A visible DOM can still be loading: Electron queues executeJavaScript until the main frame finishes. */
export async function navigateGuest(guest: Guest, url: string, sleep?: (ms: number) => Promise<unknown>, execution?: BrowserExecution, reload = false) {
  const target = new URL(url)
  const samePage = !reload && guest.getURL() === target.href

  if (samePage && !guest.isLoadingMainFrame?.()) { return }
  let loaded = false
  let failure: Error | undefined

  const ready = (event?: Event) => {
    if ((event as Event & { isMainFrame?: boolean } | undefined)?.isMainFrame === false) { return }
    const actual = guest.getURL()

    if (searchDowngrade(actual, target)) {
      failure = new BrowserReadinessError('小红书搜索跳转到非 HTTPS 页面，已停止读取', 'PAGE_UNAVAILABLE')
    }

    loaded = matchesDocument(actual, target)
  }

  const failed = (event: Event) => {
    failure = loadError(event, target) ?? failure
  }

  const events = ['dom-ready', 'did-navigate-in-page', 'did-stop-loading']

  for (const name of events) { guest.addEventListener(name, ready) }
  guest.addEventListener('did-fail-load', failed)

  try {
    const navigate = async () => {
      execution?.assert()

      if (samePage) {
        ready()
      } else {
        void guest.loadURL(target.href).catch((reason: Error & { code?: string; errno?: number }) => {
          if (reason.code !== 'ERR_ABORTED' && reason.errno !== -3) {
            failure = new BrowserReadinessError(`网页导航失败：${reason.message}`, 'PAGE_UNAVAILABLE')
          }
        })
      }

      await waitForRead(async () => loaded || Boolean(failure), Boolean, PAGE_LOAD_MS, false, sleep, execution, false)

      if (!failure) {
        if (execution) { await waitForDocument(guest, execution, sleep) } else {
          await waitForRead(async () => !guest.isLoadingMainFrame?.(), Boolean, PAGE_LOAD_MS, false, sleep)
        }
      }
    }

    if (execution) { await execution.loading(navigate, PAGE_LOAD_MS, `页面加载（${target.pathname}）`) } else { await evidenceDeadline(navigate, Date.now() / 1000 + PAGE_LOAD_MS / 1000, PAGE_LOAD_MS) }

    if (failure) { throw failure }
  } finally {
    for (const name of events) { guest.removeEventListener(name, ready) }
    guest.removeEventListener('did-fail-load', failed)
  }
}
