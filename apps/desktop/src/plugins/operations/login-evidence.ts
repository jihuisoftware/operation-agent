import { type BrowserExecution, BrowserExecutionError } from './browser-execution'
import { LOGIN_MS } from './browser-timeouts'
import type { LoginObservation } from './login-state'

const STABLE_NEGATIVE_MS = 3000
const STABLE_LOGIN_BUTTON_MS = 8000
const BLANK_RELOAD_MS = 5000
const negative = (observation: LoginObservation) => ['logged_out', 'verification'].includes(observation.state)

/** One page must expose the same negative evidence over time; past login is never an override. */
export class LoginEvidence {
  private candidate: { scope: string; state: string; since: number } | null = null

  observe(observation: LoginObservation, scope: string): LoginObservation | null {
    if (observation.loading || !negative(observation)) {
      this.candidate = null

      return observation.loading ? null : observation
    }

    const signal = observation.signal || observation.state
    if (!this.candidate || this.candidate.scope !== scope || this.candidate.state !== signal) {
      this.candidate = { scope, state: signal, since: Date.now() }
    }

    const delay = signal === 'login_button' ? STABLE_LOGIN_BUTTON_MS : STABLE_NEGATIVE_MS

    return Date.now() - this.candidate.since >= delay ? observation : null
  }

  reset() { this.candidate = null }
}

export async function confirmLogin(read: () => Promise<LoginObservation>, scope: () => string,
  execution: BrowserExecution, requireIdentity: boolean, sleep: (ms: number) => Promise<unknown> = ms => new Promise(resolve => setTimeout(resolve, ms)),
  reloadBlank?: () => Promise<void>) {
  const evidence = new LoginEvidence()
  const deadline = execution.workNow() + LOGIN_MS
  let waitingForIdentity = requireIdentity
  let blankSince: number | undefined
  let reloaded = false

  while (execution.workNow() < deadline) {
    execution.assert()
    const page = scope()
    const loadingVersion = execution.loadingVersion
    const observation = await execution.wait(read, execution.remainingMs(), false, '账号观察复合步骤')

    if (loadingVersion !== execution.loadingVersion || page !== scope()) {
      evidence.reset()
      blankSince = undefined
      waitingForIdentity = true
      continue
    }

    if (negative(observation)) { waitingForIdentity = true }
    const confirmed = evidence.observe(observation, page)

    blankSince = confirmed?.signal === 'blank' ? blankSince ?? execution.workNow() : undefined
    if (reloadBlank && !reloaded && blankSince !== undefined && execution.workNow() - blankSince >= BLANK_RELOAD_MS) {
      reloaded = true
      await reloadBlank()
      blankSince = undefined
      continue
    }

    if (confirmed && confirmed.state !== 'unknown' && (confirmed.state !== 'logged_in' || !requireIdentity || confirmed.account_id)) {
      execution.loginSignal = confirmed.signal
      return confirmed
    }

    if (confirmed?.state === 'unknown' && !waitingForIdentity) { return confirmed }
    await execution.wait(() => sleep(Math.max(0, Math.min(500, deadline - execution.workNow()))), 5000, false, '账号观察时钟')
  }

  execution.loginSignal = blankSince !== undefined ? 'blank' : 'timeout'
  const message = blankSince !== undefined ? '小红书页面仍为空白，请重新打开运营页面后再检查账号' :
    '登录状态仍未确认，请等待页面加载完成后手动继续'
  throw new BrowserExecutionError(message, 'BROWSER_UNAVAILABLE')
}
