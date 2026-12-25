import { type BrowserExecution, BrowserExecutionError } from './browser-execution'
import { LOGIN_MS } from './browser-timeouts'
import type { LoginObservation } from './login-state'

const STABLE_NEGATIVE_MS = 3000
const STABLE_LOGIN_BUTTON_MS = 8000
const BLANK_RELOAD_MS = 5000
const negative = (observation: LoginObservation) => ['logged_out', 'verification'].includes(observation.state)

/** One page must expose the same negative evidence over time; past login is never an override. */
export class LoginEvidence {
  private candidate: { scope: string; state: string; since: number; count: number } | null = null

  observe(observation: LoginObservation, scope: string): LoginObservation | null {
    if (observation.loading || !negative(observation)) {
      this.candidate = null

      return observation.loading ? null : observation
    }

    const signal = observation.signal || observation.state
    if (!this.candidate || this.candidate.scope !== scope || this.candidate.state !== signal) {
      this.candidate = { scope, state: signal, since: Date.now(), count: 0 }
    }

    this.candidate.count++
    const delay = signal === 'login_button' ? STABLE_LOGIN_BUTTON_MS : STABLE_NEGATIVE_MS

    return Date.now() - this.candidate.since >= delay ? observation : null
  }

  progress() {
    return { count: this.candidate?.count ?? 0, ms: this.candidate ? Date.now() - this.candidate.since : 0 }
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
  let missing = 0

  async function recoverIdentity(sample: LoginObservation, page: string, required: boolean) {
    if (!required || !execution.strategy || sample.state !== 'unknown' || sample.loading ||
        page !== scope() || page !== execution.guest.getURL() || ++missing !== 8) {return sample}

    const finish = await execution.strategy.recovery.begin('login', sleep)
    if (!finish) {return sample}
    const observed = await execution.wait(read, execution.remainingMs(), false, '复核登录身份')
    const expected = execution.command.payload.account_id
    await finish(page === scope() && observed.state === 'logged_in' && Boolean(observed.account_id) &&
      (!expected || expected === observed.account_id))
    return observed
  }

  while (execution.workNow() < deadline) {
    execution.assert()
    const page = scope()
    const loadingVersion = execution.loadingVersion
    let observation: LoginObservation
    try {
      observation = await execution.wait(read, execution.remainingMs(), false, '账号观察复合步骤')
    } catch (error) {
      if (!execution.controller.signal.aborted) {
        execution.login.error('SCRIPT_ERROR', error)
        execution.login.abort('SCRIPT_ERROR', execution.dispatchState)
      }
      throw error
    }

    observation = await recoverIdentity(observation, page, waitingForIdentity)

    const redirected = page !== scope()
    if (loadingVersion !== execution.loadingVersion || redirected) {
      if (redirected) { execution.login.page('redirect') }
      evidence.reset()
      blankSince = undefined
      waitingForIdentity = true
      continue
    }

    if (negative(observation)) { waitingForIdentity = true }
    const confirmed = evidence.observe(observation, page)
    execution.login.sample(observation, Boolean(confirmed), evidence.progress())

    blankSince = confirmed?.signal === 'blank' ? blankSince ?? execution.workNow() : undefined
    if (reloadBlank && !reloaded && blankSince !== undefined && execution.workNow() - blankSince >= BLANK_RELOAD_MS) {
      reloaded = true
      await reloadBlank()
      blankSince = undefined
      continue
    }

    if (confirmed && (confirmed.state === 'unknown' ? !waitingForIdentity :
      confirmed.state !== 'logged_in' || !requireIdentity || confirmed.account_id)) {
      if (confirmed.state !== 'unknown') { execution.loginSignal = confirmed.signal }
      const { state, account_id, signal } = confirmed

      return { state, account_id, ...(signal ? { signal } : {}) }
    }
    await execution.wait(() => sleep(Math.max(0, Math.min(500, deadline - execution.workNow()))), 5000, false, '账号观察时钟')
  }

  execution.login.error('LOGIN_TIMEOUT')
  execution.login.abort('LOGIN_TIMEOUT', execution.dispatchState)
  execution.loginSignal = blankSince !== undefined ? 'blank' : 'timeout'
  const message = blankSince !== undefined ? '小红书页面仍为空白，请重新打开运营页面后再检查账号' :
    '登录状态仍未确认，请等待页面加载完成后手动继续'
  throw new BrowserExecutionError(message, 'BROWSER_UNAVAILABLE')
}
