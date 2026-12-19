import { afterEach, expect, it, vi } from 'vitest'

import { BrowserExecution } from './browser-execution'
import { LoginDiagnostics } from './login-diagnostics'
import { confirmLogin, LoginEvidence } from './login-evidence'
import type { Guest } from './types'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function fixture() {
  const record = vi.fn(async (_value: Record<string, unknown>) => undefined)
  vi.stubGlobal('hermesDesktop', { loginDiagnostics: { record } })
  const guest = document.createElement('div') as unknown as Guest
  guest.setAttribute('partition', 'persist:operations-' + 'b'.repeat(64))
  guest.getURL = () => 'https://www.xiaohongshu.com/user/profile/private-user?xsec_token=secret'
  const execution = new BrowserExecution({
    id: 'c'.repeat(32), kind: 'account', expires: Date.now() / 1000 + 120,
    payload: { run_id: 'a'.repeat(32), account_id: 'private-user', text: 'private-message' }
  }, guest)
  execution.login.begin('account')
  return { execution, guest, rows: () => record.mock.calls.map(([value]) => value) }
}

it('records the confirmed negative sample and only logs changes during polling', async () => {
  vi.useFakeTimers()
  const { guest, execution, rows } = fixture()
  const pending = confirmLogin(async () => ({
    state: 'logged_out', account_id: '', signal: 'login_button', diagnostic: { rule: 'login_button', keyword: '登录', conflict: true }
  }), () => guest.getURL(), execution, true)
  await vi.advanceTimersByTimeAsync(8100)
  const result = await pending
  expect(result).toEqual({ state: 'logged_out', account_id: '', signal: 'login_button' })
  execution.observe(result.state, result.account_id)
  expect(rows().filter(row => row.event === 'LOGIN_DOM_EVIDENCE')).toHaveLength(2)
  expect(rows().at(-1)).toMatchObject({
    event: 'LOGIN_ABORT', error_code: 'AUTH_REQUIRED', source: 'task', negative_ms: 8000, negative_samples: 17,
    path: '/user/profile', command_id: 'c'.repeat(32), run_id: 'a'.repeat(32), partition: 'b'.repeat(12),
    rule: 'login_button', conflict: true, confirmed: true
  })
  expect(JSON.stringify(rows())).not.toMatch(/private-user|secret|xsec_token|private-message/)
})

it('links an observer interruption to the active task and identifies a safe script failure category', () => {
  const { guest, execution, rows } = fixture()
  const monitor = new LoginDiagnostics(guest, 'xiaohongshu')
  monitor.error('SCRIPT_ERROR', new Error('WebContents destroyed; private-message'))
  monitor.sample({ state: 'logged_out', account_id: '', diagnostic: { rule: 'login_panel' } }, true,
    { count: 3, ms: 4000 })
  execution.observe('logged_out', '', 'monitor')
  expect(rows()).toContainEqual(expect.objectContaining({ error_detail: 'guest_detached', source: 'monitor' }))
  expect(rows().at(-1)).toMatchObject({ event: 'LOGIN_ABORT', source: 'monitor', rule: 'login_panel',
    negative_ms: 4000, run_id: 'a'.repeat(32) })
  expect(JSON.stringify(rows())).not.toContain('private-message')
  execution.finish()
  monitor.page('loaded')
  expect(rows().at(-1)).not.toHaveProperty('run_id')
})

it('reports blank page timeout independently of an explicit logout', async () => {
  vi.useFakeTimers()
  const { guest, execution, rows } = fixture()
  const pending = confirmLogin(async () => ({
    state: 'unknown', account_id: '', diagnostic: { rule: 'no_identity', blank: true }
  }), () => guest.getURL(), execution, true)
  const failure = expect(pending).rejects.toMatchObject({ code: 'BROWSER_UNAVAILABLE' })
  await vi.advanceTimersByTimeAsync(46000)
  await failure
  expect(rows().at(-1)).toMatchObject({ event: 'LOGIN_ABORT', error_code: 'LOGIN_TIMEOUT', blank: true })
  expect(rows().filter(row => row.event === 'LOGIN_DOM_EVIDENCE')).toHaveLength(1)
})

it('clears the negative clock after a navigation or a positive reading', () => {
  const evidence = new LoginEvidence()
  evidence.observe({ state: 'logged_out', account_id: '' }, 'first')
  evidence.observe({ state: 'logged_out', account_id: '' }, 'next')
  expect(evidence.progress().count).toBe(1)
  evidence.observe({ state: 'logged_in', account_id: 'me' }, 'next')
  expect(evidence.progress()).toEqual({ count: 0, ms: 0 })
})
