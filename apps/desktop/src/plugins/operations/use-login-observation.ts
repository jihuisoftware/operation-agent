import { host } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'

import type { BrowserExecution } from './browser-execution'
import { LOGIN_MS } from './browser-timeouts'
import { LoginDiagnostics } from './login-diagnostics'
import { LoginEvidence } from './login-evidence'
import { inspectLoginPage, loginPlatform } from './login-page'
import { $loginStatusRevision, type LoginObservation } from './login-state'
import { editorWithoutIdentity } from './publish-login'
import { readSiteLogin } from './site-login'
import type { Api, Guest } from './types'

// Merely opening a user-added shortcut must not start inspecting its document.
const monitored = new WeakSet<Guest>()
const manualChecks = new WeakMap<Guest, number>()

export function requestLoginCheck(guest: Guest) {
  monitored.add(guest)
  manualChecks.set(guest, (manualChecks.get(guest) ?? 0) + 1)
  guest.dispatchEvent(new Event('operations-login-check'))
}

interface LoginObservationProps {
  connection: () => symbol | null
  api: Api
  guest: Guest
  worker: string
  platform: string
  origin?: string
  onStatus: (status: string) => void
  currentTask?: () => BrowserExecution | undefined
}

async function inspectWithDeadline(guest: Guest, platform: string, origin?: string): Promise<LoginObservation> {
  if (guest.isLoadingMainFrame?.()) { return { state: 'unknown', account_id: '', loading: true } }
  let timer: ReturnType<typeof setTimeout> | undefined

  try {
    return await Promise.race([
      origin || platform === 'wechat' ? readSiteLogin(guest, platform, origin ?? 'https://mp.weixin.qq.com') : guest.executeJavaScript(
        `(${inspectLoginPage.toString()})(${JSON.stringify(platform)}, true)`
      ) as Promise<LoginObservation>,
      new Promise<LoginObservation>((_, reject) => {
        timer = setTimeout(() => reject(new Error('登录检查超时')), 5000)
      })
    ])
  } finally {
    clearTimeout(timer)
  }
}

function matchesOrigin(guest:Guest,url:string,platform:string,origin?:string){
  return origin ? monitored.has(guest)&&url.startsWith(origin + '/') : loginPlatform(url)===platform
}

function observeTask(task: BrowserExecution, url: string, observation: LoginObservation) {
  task.observe(observation.state, observation.account_id, 'monitor')

  // The editor can omit its profile link. Do not race the task's live same-session check.
  if (task.command.kind === 'publish' && editorWithoutIdentity(url, observation)) { return false }

  return !task.controller.signal.aborted
}

export function useLoginObservation({ api, connection, guest, worker, platform, origin, onStatus, currentTask }: LoginObservationProps) {
  // API/owner callbacks can change while the same guest remains mounted and ready.
  const readyGuest = useRef<Guest | null>(null)

  // Readiness comes from guest lifecycle events, not mirrored React/atom state.
  // eslint-disable-next-line no-restricted-syntax
  useEffect(() => {
    let disposed = false
    let busy = false
    let generation = 0
    const evidence = new LoginEvidence()
    let lastProblem = ''
    let lastReported: LoginObservation | undefined
    let session: symbol | null = null
    let reportKey = ''
    let failures = 0
    let retryAt = 0
    let deadline = 0
    const diagnostics = new LoginDiagnostics(guest, platform)

    const report = async (observation: LoginObservation, manual: boolean, started: number, connected: symbol) => {
      const key = JSON.stringify([observation.state, observation.account_id, observation.signal])

      if (manual || key !== reportKey) {
        reportKey = key
        failures = 0
        retryAt = 0
      }

      if (!manual && lastReported?.state === observation.state && lastReported.account_id === observation.account_id) {
        return false
      }

      if (Date.now() < retryAt) { return false }

      if (manual) { manualChecks.set(guest, (manualChecks.get(guest) ?? 1) - 1) }

      const current = () => !disposed && started === generation && connected === connection()

      try {
        await api('/platforms/observe', {
          worker, platform, state: observation.state, account_id: observation.account_id,
          ...(manual ? { manual: true } : {}),
          ...(observation.signal ? { signal: observation.signal } : {})
        })
      } catch (error) {
        if (!current()) { return false }
        diagnostics.error('OBSERVE_FAILED', error)
        failures += 1
        retryAt = Date.now() + ([5000, 15000][failures - 1] ?? Infinity)
        onStatus(`登录状态未同步：${String(error)}${failures >= 3 ? '；请手动检查登录状态' : ''}`)

        return true
      }

      if (!current()) { return false }
      reportKey = ''
      lastReported = observation
      $loginStatusRevision.set($loginStatusRevision.get() + 1)

      if (['logged_out', 'verification'].includes(observation.state) && lastProblem !== observation.state) {
        host.notify({ kind: 'info', message: '平台页面需要登录或验证，请到“平台登录状态”处理后再执行重复任务。' })
      }

      lastProblem = observation.state

      return true
    }

    const observe = async () => {
      if (disposed || busy || readyGuest.current !== guest || !guest.isConnected) {
        return
      }

      const manual = !!manualChecks.get(guest)
      const task = currentTask?.()
      const connected = connection()

      // Local task safety checks must still see logout/verification during network loss.
      if (!connected && !task) { return }

      if (connected !== session) {
        session = connected
        lastReported = undefined
        reportKey = ''
        evidence.reset()
        deadline = 0
      }

      const url = guest.getURL()

      if (!matchesOrigin(guest,url,platform,origin)) {
        return
      }

      diagnostics.begin('account')
      const started = generation
      let reported = false

      if (manual && !deadline) { deadline = Date.now() + LOGIN_MS }
      busy = true

      try {
        let observation: LoginObservation

        try {
          observation = await inspectWithDeadline(guest, platform, origin)
        } catch (error) {
          if (!disposed && started === generation) {
            diagnostics.error(error instanceof Error && error.message === '登录检查超时' ? 'SCRIPT_TIMEOUT' : 'SCRIPT_ERROR', error)
          }

          observation = { state: 'unknown', account_id: '', signal: 'unreadable' }
        }

        if (disposed || started !== generation || guest.getURL() !== url || task !== currentTask?.()) {
          return
        }

        const confirmed = evidence.observe(observation, `${task?.epoch ?? 'page'}:${started}:${url}`)

        diagnostics.sample(observation, Boolean(confirmed), evidence.progress())

        if (!confirmed && (!manual || Date.now() < deadline)) { return }
        observation = confirmed ?? { state: 'unknown', account_id: '', signal: 'timeout' }
        deadline = 0

        if (!manual && task && !observeTask(task, url, observation)) {
          lastReported = undefined

          return
        }

        if (!connected || connected !== connection()) { return }
        reported = await report(observation, manual, started, connected)
      } finally {
        busy = false

        if (!disposed && reported && !deadline && manualChecks.get(guest)) { inspect() }
      }
    }

    const navigate = () => {
      generation += 1
      reportKey = ''
      diagnostics.page('start')
      evidence.reset()
      readyGuest.current = null
    }

    const inspect = () => {
      void observe().catch(error => {
        if (!disposed) {
          diagnostics.error('SCRIPT_ERROR', error)
          onStatus(`登录页面暂不可读取：${String(error)}`)
        }
      })
    }

    const loadFailure = (event: Event) => {
      const detail = event as Event & { isMainFrame: boolean; errorCode: number }

      if (detail.isMainFrame && detail.errorCode !== -3) {
        diagnostics.page('load_failed', detail.errorCode)
        diagnostics.error('NAVIGATION_FAILED', undefined, detail.errorCode)
      }
    }

    const crashed = (event: Event) => {
      const detail = event as Event & { details?: { reason?: string } }
      diagnostics.page('renderer_gone', undefined, detail.details?.reason)
      diagnostics.error('RENDERER_GONE')
    }

    const ready = (event: Event) => {
      diagnostics.page(event.type === 'dom-ready' ? 'dom_ready' : event.type === 'did-stop-loading' ? 'loaded' : 'in_page')
      readyGuest.current = guest

      if (manualChecks.get(guest) || currentTask?.()) { inspect() }
    }

    guest.addEventListener('did-fail-load', loadFailure)
    guest.addEventListener('render-process-gone', crashed)
    guest.addEventListener('did-start-loading', navigate)
    guest.addEventListener('dom-ready', ready)
    guest.addEventListener('did-stop-loading', ready)
    guest.addEventListener('did-navigate-in-page', ready)
    guest.addEventListener('operations-login-check', inspect)
    const timer = setInterval(inspect, 2000)

    if (manualChecks.get(guest)) { inspect() }

    return () => {
      disposed = true
      diagnostics.finish()
      clearInterval(timer)
      guest.removeEventListener('operations-login-check', inspect)
      guest.removeEventListener('did-fail-load', loadFailure)
      guest.removeEventListener('render-process-gone', crashed)
      guest.removeEventListener('did-start-loading', navigate)
      guest.removeEventListener('dom-ready', ready)
      guest.removeEventListener('did-stop-loading', ready)
      guest.removeEventListener('did-navigate-in-page', ready)
    }
  }, [api, connection, guest, worker, platform, origin, onStatus, currentTask])
}
