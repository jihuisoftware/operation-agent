import { afterEach, expect, it, vi } from 'vitest'

import { createBrowserPower, interruption } from './browser-power'
type BrowserPowerApi = NonNullable<NonNullable<Window['hermesDesktop']>['browserPower']>
type BrowserPowerEntry = Awaited<ReturnType<BrowserPowerApi['begin']>>

afterEach(() => { vi.unstubAllGlobals() })

const entry: BrowserPowerEntry = { connectionId: 'local', profile: 'one', account_id: 'account', business_id: 'b', topic_id: 't',
  command_id: 'cmd', worker: 'old-worker', guest_id: 1, epoch: 'before-sleep', expires: 123,
  phase: 'read_only', interrupted: true, reason: 'SYSTEM_SUSPENDED', sleep_started_at: 100 }

it('replays interruption before one read-only probe, without clearing a block or resuming work', async () => {
  const acknowledged = vi.fn()

  const state = vi.fn().mockResolvedValueOnce({ epoch: 'wake', suspended: false, slept: true, entries: [entry] })
    .mockResolvedValue({ epoch: 'wake', suspended: false, slept: true, entries: [] })

  window.hermesDesktop = { browserPower: { state, acknowledged, onChange: () => () => {} } as unknown as BrowserPowerApi } as Window['hermesDesktop']
  const api = vi.fn().mockResolvedValueOnce({ ok: true }).mockResolvedValueOnce({ state: 'ready', detail: '账号已确认；等待手动继续' })
  const power = createBrowserPower(entry, api, { current: { pending: null, worker: 'new-worker' } }, vi.fn())
  expect(await power.beforePoll(false)).toBe(false)
  power.heartbeat(power.revision, Date.now(), true)
  expect(await power.beforePoll(false)).toBe(true)
  expect(api.mock.calls.map(call => call[0])).toEqual(['/worker/interrupted?business_id=b&topic_id=t', '/workspaces/worker/revalidate'])
  expect(acknowledged).toHaveBeenCalledWith(entry, 'cmd')
  await power.beforePoll(false)
  expect(api).toHaveBeenCalledTimes(2)
  power.dispose()
})

it('never probes while a human owns the page and keeps submission uncertainty', async () => {
  const state = vi.fn()
  window.hermesDesktop = { browserPower: { state, onChange: () => () => {} } as unknown as BrowserPowerApi } as Window['hermesDesktop']
  const power = createBrowserPower(entry, vi.fn(), { current: { pending: null } }, vi.fn())
  expect(await power.beforePoll(true)).toBe(true)
  expect(state).not.toHaveBeenCalled()
  expect(interruption({ ...entry, phase: 'submission_started' })).toMatchObject({ state: 'unknown', submitted: true })
  power.dispose()
})

it('invalidates stale heartbeats and probe results across consecutive sleep cycles', async () => {
  let change!: Parameters<BrowserPowerApi['onChange']>[0]
  let snapshot = { epoch: 'first', suspended: false, slept: true, entries: [] }

  const native = {
    state: async () => snapshot,
    onChange: (callback: typeof change) => {
      change = callback

      return () => {}
    }
  }

  vi.stubGlobal('hermesDesktop', { browserPower: native })
  let resolve!: (response: { state: string; detail: string }) => void

  const api = vi.fn().mockReturnValueOnce(new Promise(done => { resolve = done }))
    .mockResolvedValueOnce({ state: 'failed', detail: '未确认' })
    .mockResolvedValueOnce({ state: 'ready', detail: '已确认' })

  const status = vi.fn()
  const power = createBrowserPower(entry, api, { current: { pending: null, worker: 'worker' } }, status)

  const wake = (epoch: string) => {
    change({ ...snapshot, epoch, suspended: true })
    snapshot = { ...snapshot, epoch }
    change(snapshot)
  }

  const initial = power.revision
  power.heartbeat(initial, Date.now(), true)
  const pending = power.beforePoll(false)
  await vi.waitFor(() => expect(api).toHaveBeenCalledTimes(1))
  wake('second')
  power.heartbeat(initial, Date.now(), true)
  expect(power.currentConnection()).toBeNull()
  resolve({ state: 'ready', detail: '旧检查' })
  expect(await pending).toBe(false)
  expect(status).not.toHaveBeenCalledWith('旧检查')
  power.heartbeat(power.revision, Date.now(), true)
  expect(await power.beforePoll(false)).toBe(false)
  expect(power.probeOnly).toBe(true)
  wake('third')
  expect(await power.beforePoll(false)).toBe(false)
  power.heartbeat(power.revision, Date.now(), true)
  expect(await power.beforePoll(false)).toBe(true)
  expect(power.probeOnly).toBe(false)
  expect(api).toHaveBeenCalledTimes(3)
  power.dispose()
})

it('expires a heartbeat before the backend cutoff and ignores slow poll responses', () => {
  vi.useFakeTimers()

  try {
    vi.stubGlobal('hermesDesktop', {})
    const power = createBrowserPower(entry, vi.fn(), { current: { pending: null } }, vi.fn())
    const sentAt = Date.now()
    power.heartbeat(power.revision, sentAt, true)
    const original = power.currentConnection()
    expect(original).not.toBeNull()
    vi.advanceTimersByTime(15000)
    expect(power.currentConnection()).toBeNull()
    power.heartbeat(power.revision, sentAt, true)
    expect(power.currentConnection()).toBeNull()
    power.heartbeat(power.revision, Date.now(), true)
    expect(power.currentConnection()).not.toBe(original)
    expect(power.currentConnection()).not.toBeNull()
    power.dispose()
  } finally {
    vi.useRealTimers()
  }
})

it('rechecks transient wake failures twice with new idempotent probes and bounded delays', async () => {
  vi.useFakeTimers()

  try {
    const state = async () => ({ epoch: 'wake', suspended: false, slept: true, entries: [] })
    vi.stubGlobal('hermesDesktop', { browserPower: { state, onChange: () => () => {} } })
    const api = vi.fn().mockResolvedValue({ state: 'failed', retryable: true, detail: '页面未就绪' })
    const power = createBrowserPower(entry, api, { current: { pending: null, worker: 'window' } }, vi.fn())

    const tick = async (ms: number) => {
      vi.advanceTimersByTime(ms)
      power.heartbeat(power.revision, Date.now(), true)
      expect(await power.beforePoll(false)).toBe(false)
      expect(power.probeOnly).toBe(true)
    }

    await tick(0)
    await tick(4900)
    expect(api).toHaveBeenCalledTimes(1)
    await tick(100)
    await tick(14900)
    expect(api).toHaveBeenCalledTimes(2)
    await tick(100)
    await tick(60000)
    expect(new Set(api.mock.calls.map(([, body]) => body.wake_epoch)).size).toBe(3)
    expect(api).toHaveBeenCalledTimes(3)
    power.dispose()
  } finally {
    vi.useRealTimers()
  }
})
