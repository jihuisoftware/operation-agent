import { host } from '@hermes/plugin-sdk'
import { act, cleanup, render } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { BrowserExecution } from './browser-execution'
import { $loginNavigation, $loginRequest, $loginWorker } from './login-state'
import { $showOperationsBrowser } from './state'
import type { Api, Guest } from './types'
import { requestLoginCheck, useLoginObservation } from './use-login-observation'
import { usePlatformLogin } from './use-platform-login'

vi.mock('@hermes/plugin-sdk', async () => {
  const { useStore } = await import('@nanostores/react')

  return { useValue: useStore, host: { notify: vi.fn() } }
})
const owner = { connectionId: 'local', profile: 'one' }

const connected = Symbol()

function fixture(connection: () => symbol | null = () => connected, currentTask?: () => BrowserExecution | undefined) {
  const guest = window.document.createElement('div') as unknown as Guest
  window.document.body.append(guest)
  guest.getURL = vi.fn(() => 'https://www.xiaohongshu.com/explore')
  guest.loadURL = vi.fn(async () => undefined)
  guest.executeJavaScript = vi.fn(async () => ({ state: 'logged_in', account_id: 'me' }))
  const api = vi.fn(async () => ({ ok: true })) as unknown as Api
  const takeOver = vi.fn(async (): Promise<void> => undefined)

  const onStatus = vi.fn()

  const openPage = async (request: { url: string }) => { await guest.loadURL(request.url) }

  function Monitor({ currentApi = api }: { currentApi?: Api }) {
    usePlatformLogin({ openPage, owner, worker: 'window', takeOver })
    useLoginObservation({ api: currentApi, connection, guest, worker: 'window', platform: 'xiaohongshu', onStatus, currentTask })

    return null
  }

  const view = render(<Monitor />)

  return { guest, api, takeOver, ...view, replaceApi: (currentApi: Api) => view.rerender(<Monitor currentApi={currentApi} />) }
}

afterEach(() => {
  cleanup()
  window.document.body.innerHTML = ''
  $loginRequest.set(null)
  $loginWorker.set(null)
  $loginNavigation.set(null)
  $showOperationsBrowser.set(false)
  vi.useRealTimers()
  vi.clearAllMocks()
})

it('keeps an unlabelled editor from overwriting a publication check, but stops on account change', async () => {
  vi.useFakeTimers()
  const { guest, api } = fixture(undefined, () => task)

  const task = new BrowserExecution({ id: 'post', kind: 'publish', payload: { account_id: 'me' },
    expires: Date.now() / 1000 + 120 }, guest)

  vi.mocked(guest.getURL).mockReturnValue('https://creator.xiaohongshu.com/publish/publish')
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'unknown', account_id: '', diagnostic: { rule: 'no_identity' } })
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')); await vi.advanceTimersByTimeAsync(2100) })
  expect(api).not.toHaveBeenCalled()
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'other' })
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(task.controller.signal.reason).toMatchObject({ code: 'ACCOUNT_CHANGED' })
  task.finish()
})

it('polls ready guests but only reports changed automatic results and every manual request', async () => {
  vi.useFakeTimers()
  const { guest, api } = fixture()
  await act(async () => {
    guest.dispatchEvent(new Event('dom-ready'))
    guest.dispatchEvent(new Event('did-stop-loading'))
    await vi.advanceTimersByTimeAsync(60000)
  })
  expect(vi.mocked(guest.executeJavaScript).mock.calls.length).toBeGreaterThan(1)
  expect(api).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenCalledWith('/platforms/observe', {
    worker: 'window', platform: 'xiaohongshu', state: 'logged_in', account_id: 'me'
  })
  await act(async () => { requestLoginCheck(guest); requestLoginCheck(guest) })
  expect(api).toHaveBeenCalledWith('/platforms/observe', {
    manual: true,
    worker: 'window',
    platform: 'xiaohongshu',
    state: 'logged_in',
    account_id: 'me'
  })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(60000)
  })
  expect(api).toHaveBeenCalledTimes(3)
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'next' })
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
  expect(api).toHaveBeenLastCalledWith('/platforms/observe', expect.objectContaining({ account_id: 'next' }))
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_out', account_id: '' })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(60000)
  })
  expect(api).toHaveBeenCalledTimes(5)
  expect(host.notify).toHaveBeenCalledTimes(1)
  expect(guest.loadURL).not.toHaveBeenCalled()
})

it('waits for takeover before navigating and ignores requests for another Profile', async () => {
  const { guest, takeOver } = fixture()
  let paused!: () => void
  takeOver.mockImplementation(
    () =>
      new Promise<void>(resolve => {
        paused = resolve
      })
  )
  const request = { owner, platform: 'xiaohongshu', url: 'https://www.xiaohongshu.com/explore', id: 'first' }
  await act(async () => {
    $loginRequest.set({ ...request, owner: { ...owner, profile: 'two' } })
  })
  expect(takeOver).not.toHaveBeenCalled()
  await act(async () => {
    $loginRequest.set({ ...request, id: 'second' })
  })
  expect(guest.loadURL).not.toHaveBeenCalled()
  await act(async () => {
    paused()
  })
  expect(guest.loadURL).toHaveBeenCalledWith(request.url)
  expect($showOperationsBrowser.get()).toBe(true)
})

it('drops an observation after navigation and does not navigate after its owner unmounts', async () => {
  const { guest, api, takeOver, unmount } = fixture()
  let inspected!: (value: unknown) => void
  vi.mocked(guest.executeJavaScript).mockImplementation(
    () =>
      new Promise(resolve => {
        inspected = resolve
      })
  )
  await act(async () => {
    guest.dispatchEvent(new Event('dom-ready'))
    requestLoginCheck(guest)
  })
  await act(async () => {
    guest.dispatchEvent(new Event('did-start-loading'))
    inspected({ state: 'logged_in', account_id: 'old' })
  })
  expect(api).not.toHaveBeenCalled()
  let paused!: () => void
  takeOver.mockImplementation(
    () =>
      new Promise<void>(resolve => {
        paused = resolve
      })
  )
  await act(async () => {
    $loginRequest.set({ owner, platform: 'xiaohongshu', url: 'https://www.xiaohongshu.com/explore', id: 'pending' })
  })
  unmount()
  expect($loginNavigation.get()).toBeNull()
  await act(async () => {
    paused()
  })
  expect(guest.loadURL).not.toHaveBeenCalled()
})

it('finishes a pending manual check after a transient SPA login prompt', async () => {
  vi.useFakeTimers()
  const { guest, api } = fixture()
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_out', account_id: '' })
  await act(async () => {
    guest.dispatchEvent(new Event('dom-ready'))
    requestLoginCheck(guest)
  })
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'mine' })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000)
  })
  expect(api).toHaveBeenLastCalledWith('/platforms/observe', {
    manual: true,
    worker: 'window',
    platform: 'xiaohongshu',
    state: 'logged_in',
    account_id: 'mine'
  })
  expect(guest.loadURL).not.toHaveBeenCalled()
})

it('resumes polling an already loaded page after the API binding changes', async () => {
  vi.useFakeTimers()
  const { guest, replaceApi } = fixture()
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')) })
  const nextApi = vi.fn(async () => ({ ok: true })) as unknown as Api
  replaceApi(nextApi)
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
  expect(nextApi).toHaveBeenCalledTimes(1)
  await act(async () => { requestLoginCheck(guest) })
  expect(nextApi).toHaveBeenCalledWith('/platforms/observe', {
    manual: true, worker: 'window', platform: 'xiaohongshu', state: 'logged_in', account_id: 'me'
  })
})

it('defers a requested check until loading stops without another dom-ready event', async () => {
  vi.useFakeTimers()
  const { guest, api } = fixture()
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')) })
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'next' })
  await act(async () => {
    guest.dispatchEvent(new Event('did-start-loading'))
    requestLoginCheck(guest)
    await vi.advanceTimersByTimeAsync(2000)
  })
  expect(api).not.toHaveBeenCalled()
  await act(async () => { guest.dispatchEvent(new Event('did-stop-loading')) })
  expect(api).toHaveBeenLastCalledWith('/platforms/observe', {
    manual: true, worker: 'window', platform: 'xiaohongshu', state: 'logged_in', account_id: 'next'
  })
})

it('surfaces takeover failure without opening a page and permits a new authorization attempt', async () => {
  const { guest, takeOver } = fixture()
  takeOver.mockRejectedValueOnce(new Error('窗口暂不可用'))
  const request = { owner, platform: 'xiaohongshu', url: 'https://www.xiaohongshu.com/explore', id: 'failed' }
  await act(async () => { $loginRequest.set(request) })
  expect(guest.loadURL).not.toHaveBeenCalled()
  expect(host.notify).toHaveBeenCalledWith({ kind: 'error', message: expect.stringContaining('窗口暂不可用') })
  expect($loginNavigation.get()).toBeNull()
  await act(async () => { $loginRequest.set({ ...request, id: 'retry' }) })
  expect(guest.loadURL).toHaveBeenCalledWith(request.url)
})


it('does not persist a transient login button while the same account cookies are restored', async () => {
  vi.useFakeTimers()
  const { guest, api } = fixture()
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_out', account_id: '' })
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')); requestLoginCheck(guest) })
  expect(api).not.toHaveBeenCalled()
  await act(async () => { await vi.advanceTimersByTimeAsync(2700) })
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'me' })
  await act(async () => { await vi.advanceTimersByTimeAsync(1300) })
  expect(api).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenLastCalledWith('/platforms/observe', expect.objectContaining({ state: 'logged_in', account_id: 'me' }))
  expect(host.notify).not.toHaveBeenCalled()
})


it.each(['logged_out', 'verification'] as const)('still reports stable %s evidence after confirmation', async state => {
  vi.useFakeTimers()
  const { guest, api } = fixture()
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state, account_id: '' })
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')); requestLoginCheck(guest); await vi.advanceTimersByTimeAsync(2999) })
  expect(api).not.toHaveBeenCalled()
  await act(async () => { await vi.advanceTimersByTimeAsync(1001) })
  expect(api).toHaveBeenCalledWith('/platforms/observe', { manual: true, worker: 'window', platform: 'xiaohongshu', state, account_id: '' })
  expect(host.notify).toHaveBeenCalledTimes(1)
})

it('does not combine negative evidence from different navigations into one logout', async () => {
  vi.useFakeTimers()
  const { guest, api } = fixture()
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_out', account_id: '' })
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')); requestLoginCheck(guest); await vi.advanceTimersByTimeAsync(2500) })
  await act(async () => { guest.dispatchEvent(new Event('did-start-loading')); guest.dispatchEvent(new Event('dom-ready')); await vi.advanceTimersByTimeAsync(1500) })
  expect(api).not.toHaveBeenCalled()
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'me' })
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
  expect(api).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenLastCalledWith('/platforms/observe', expect.objectContaining({ state: 'logged_in' }))
})

it('holds manual checks until connected, then bounds automatic retries and refreshes on reconnect', async () => {
  vi.useFakeTimers()
  let session: symbol | null = null
  const { api, guest } = fixture(() => session)
  const advance = async (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  await act(async () => {
    guest.dispatchEvent(new Event('dom-ready'))
    requestLoginCheck(guest)
  })
  await advance(8000)
  expect(api).not.toHaveBeenCalled()
  session = Symbol()
  await advance(4000)
  expect(api).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenCalledWith('/platforms/observe', expect.objectContaining({ manual: true }))
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'next' })
  vi.mocked(api).mockRejectedValue(new Error('执行窗口离线'))
  await advance(90000)
  expect(api).toHaveBeenCalledTimes(4)
  session = Symbol()
  vi.mocked(api).mockResolvedValue({ ok: true })
  await advance(6000)
  expect(api).toHaveBeenCalledTimes(5)
  expect(api).toHaveBeenLastCalledWith('/platforms/observe', expect.objectContaining({ account_id: 'next' }))
})
