import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { AccountsPage } from './accounts'
import { executeBrowser } from './browser'
import { openCollectedNote } from './collected-note-navigation'
import { $loginRequest } from './login-state'
import { SearchLesson } from './search-lesson'
import { $operationsBrowserActivity, $showOperationsBrowser } from './state'
import type { Guest } from './types'
import { OperationsWorker } from './worker'
import { $pendingLeave, discardAndContinue } from './workspace-navigation'
import { $workspaceBrowser, $workspaceDirty, $workspaces, chooseScope, loadWorkspaces, ownerKey } from './workspace-state'

const workerOwner = { connectionId: 'local', profile: 'one', account_id: 'account', business_id: 'b', topic_id: 't' }
const catalog = { businesses: [{ id: 'b', name: '业务', account: 'account', archived: 0 }], topics: [{ id: 't', business_id: 'b', name: '主题', archived: 0 }], accounts: [{ id: 'account', identity: '' }] }

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')
  const { useStore } = await import('@nanostores/react')

  const requestOwner = atom({ connectionId: 'local', profile: 'one' })

  return {
    ...sdk,
    host: {
      state: { requestOwner, gateway: atom('open') },
      activeConnectionId: () => requestOwner.get().connectionId,
      navigate: vi.fn(),
      notify: vi.fn(),
      openWorkspace: vi.fn(() => vi.fn()),
      revealPane: vi.fn(),
      paneVisibility: () => atom(true)
    },
    useValue: useStore
  }
})
vi.mock('./browser', () => ({ executeBrowser: vi.fn() }))
vi.mock('./execution-clock', () => ({
  createExecutionClock: (tick: () => void) => {
    const timer = setInterval(tick, 2000)

    return {
      dispose: () => clearInterval(timer),
      sleep: (ms: number) => new Promise(resolve => setTimeout(resolve, ms))
    }
  }
}))

const route = host.state.requestOwner as WritableAtom<ReturnType<typeof host.state.requestOwner.get>>
const gateway = host.state.gateway as WritableAtom<string>

afterEach(() => {
  cleanup()
  route.set({ connectionId: 'local', profile: 'one' })
  gateway.set('open')
  $workspaces.set({})
  $workspaceBrowser.set({})
  $workspaceDirty.set({})
  $pendingLeave.set(null)
  $loginRequest.set(null)
  $showOperationsBrowser.set(false)
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

async function showReadyWorker() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    $showOperationsBrowser.set(true)
  })
  // The partition digest runs outside the fake clock. Polling cannot begin
  // until the guest is actually attached.
  await vi.waitFor(() => expect(window.document.querySelector('webview[partition]')?.isConnected).toBe(true))
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
}

it.each([['publish', '/content?tab=published'], ['comment', '/interactions?tab=comment'],
  ['notification', '/interactions?tab=messages']])(
  'locates the exact %s action in a sibling topic and drops a deferred link after the lease ends', async (kind, path) => {
    vi.useFakeTimers()
    const scope = { business_id: 'b', topic_id: 'other' }
    const id = 'a'.repeat(64)

    const state = { ...catalog, current_business_id: 'b', run_epoch: 3,
      topics: [...catalog.topics, { id: 'other', business_id: 'b', name: '书店', archived: 0 }] }

    let held = true

    const rest = vi.fn(async (url: string) => {
      if (url === '/workspaces') { return state }

      if (url !== '/workspaces/worker/poll') { return {} }

      return { command: null, read_endpoint: { id: 'ep', generation: 1, ready: true },
        write_block: held ? '该账号由其他终端占用，等待原任务结束' : '',
        write_owner: held ? {scope, kind, [kind === 'notification' ? 'message_id' : 'action_id']: id, epoch: 3} : undefined }
    })

    render(<OperationsWorker ctx={{rest} as unknown as PluginContext} />)
    await showReadyWorker()
    const button = screen.getByRole('button', {name: '查看占用任务'})
    expect(screen.getByText(/书店/)).toBeTruthy()
    expect(host.navigate).not.toHaveBeenCalled()
    fireEvent.click(button)
    expect(host.navigate).toHaveBeenCalledExactlyOnceWith(path + '&record=' + id + '&business_id=b&topic_id=other')
    act(() => $workspaceDirty.set({[ownerKey(workerOwner)]: 'draft-1'}))
    fireEvent.click(button)
    expect($pendingLeave.get()).toBeTruthy()
    held = false
    await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
    expect(screen.queryByRole('button', {name:'查看占用任务'})).toBeNull()
    expect($pendingLeave.get()).toBeNull()
    act(() => discardAndContinue())
    expect($workspaceDirty.get()[ownerKey(workerOwner)]).toBe('draft-1')
    expect(host.navigate).toHaveBeenCalledTimes(1)
    expect(executeBrowser).not.toHaveBeenCalled()
  })

it('hides references outside the current business, generation and action route', async () => {
  vi.useFakeTimers()
  const valid = { scope: {business_id:'b', topic_id:'t'}, kind:'publish', action_id:'b'.repeat(64), epoch: 8 }

  const state = { ...catalog, current_business_id:'b', run_epoch:8,
    topics: [...catalog.topics, {id:'retired', business_id:'b', name:'已归档主题', archived:1}] }

  let link = valid

  const rest = vi.fn(async (url: string) => {
    if (url === '/workspaces') { return state }

    return url === '/workspaces/worker/poll' ? {
      command:null, read_endpoint:{id:'ep', generation:2, ready:true},
      write_block:'该账号由其他终端占用，等待原任务结束', write_owner:link
    } : {}
  })

  render(<OperationsWorker ctx={{rest} as unknown as PluginContext} />)
  await showReadyWorker()

  const button = () => screen.queryByRole('button', {name:'查看占用任务'})
  expect(button()).toBeTruthy()

  for (const invalid of [{...valid, epoch:7}, {...valid, scope:{business_id:'other',topic_id:'t'}},
    {...valid, scope:{business_id:'b',topic_id:'retired'}}, {...valid, scope:{business_id:'b',topic_id:'missing'}},
    {...valid,kind:'dm'}, {...valid,action_id:'a&record=b'}]) {
    link = invalid
    await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
    expect(button()).toBeNull()
  }

  link = valid
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(button()).toBeTruthy()
  act(() => gateway.set('closed'))
  expect(button()).toBeNull()
  expect(host.navigate).not.toHaveBeenCalled()
})

it('takes over before returning from the creator page and keeps the same account guest for home navigation', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  let allowTakeover!: () => void

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path.startsWith('/worker/takeover?')) { await new Promise<void>(resolve => { allowTakeover = resolve }) }

    return { ok: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    $showOperationsBrowser.set(true)
  })
  const guest = container.querySelector('webview') as Guest
  const partition = guest.getAttribute('partition')
  Object.assign(guest, { canGoBack: () => true, goBack: vi.fn(), loadURL: vi.fn(async () => {}) })
  fireEvent.click(screen.getByRole('button', { name: '返回上一页' }))
  await act(async () => { await vi.advanceTimersByTimeAsync(1) })
  expect(guest.goBack).not.toHaveBeenCalled()
  await act(async () => { allowTakeover() })
  expect(guest.goBack).toHaveBeenCalledOnce()
  fireEvent.click(screen.getByRole('button', { name: '返回首页' }))
  await act(async () => { await vi.advanceTimersByTimeAsync(1); allowTakeover() })
  expect(guest.loadURL).toHaveBeenCalledWith('https://www.xiaohongshu.com/explore')
  expect(container.querySelector('webview')).toBe(guest)
  expect(guest.getAttribute('partition')).toBe(partition)
})

it.each(['idle', 'cancel', 'confirm'])('opens a collected note in the mounted operations dock: %s', async mode => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(mode === 'confirm')
  const opened = vi.fn()

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}

    if (path.startsWith('/worker/takeover-if-idle?')) {return mode === 'idle' ? { held: true } : { needs_confirmation: true }}

    return { held: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => { await vi.advanceTimersByTimeAsync(1) })
  const guest = container.querySelector('webview') as Guest
  const partition = guest.getAttribute('partition')
  const url = 'https://www.xiaohongshu.com/search_result/abc123abc123abc123abc123?xsec_token=signed'
  guest.loadURL = vi.fn(async () => {})
  const request = { owner: workerOwner, url, opened, current: () => true }
  expect(() => openCollectedNote({ ...request, owner: { ...workerOwner, account_id: 'other' } })).toThrow('尚未就绪')
  await act(async () => { openCollectedNote(request); await vi.advanceTimersByTimeAsync(1) })
  expect(confirm).toHaveBeenCalledTimes(mode === 'idle' ? 0 : 1)
  expect(rest.mock.calls.filter(([path]) => path.startsWith('/worker/takeover?'))).toHaveLength(mode === 'confirm' ? 1 : 0)
  expect($showOperationsBrowser.get()).toBe(mode !== 'cancel')
  expect(opened).toHaveBeenCalledTimes(mode === 'cancel' ? 0 : 1)

  if (mode === 'cancel') {expect(guest.loadURL).not.toHaveBeenCalled()}
  else {expect(guest.loadURL).toHaveBeenCalledWith(url)}

  expect(container.querySelector('webview')).toBe(guest)
  expect(guest.getAttribute('partition')).toBe(partition)
  confirm.mockRestore()
})

it('keeps the hidden guest mounted and heartbeats without claiming another task while busy', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  let finish!: (result: { state: string; error: string }) => void
  vi.mocked(executeBrowser).mockImplementation(
    () =>
      new Promise(resolve => {
        finish = resolve
      })
  )
  let delivered = false

  const rest = vi.fn(async (path: string, options?: { body?: unknown }) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll') {
      const busy = (options?.body as { busy: boolean }).busy

      if (!delivered && !busy) {
        delivered = true

        return { command: { id: 'task', kind: 'publish', payload: {}, expires: Date.now() / 1000 + 120 } }
      }

      return { command: null }
    }

    return { ok: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    Object.assign(container.querySelector('webview')!, { getURL: () => 'https://www.xiaohongshu.com/explore' })
    await vi.advanceTimersByTimeAsync(1999)
  })
  const guest = container.querySelector('webview')!
  expect(guest).toBeTruthy()
  expect(guest.getAttribute('webpreferences')).toContain('backgroundThrottling=no')
  expect(guest.getAttribute('partition')).toMatch(/^persist:operations-/)
  await act(async () => {
    $showOperationsBrowser.set(true)
  })
  await act(async () => {
    $showOperationsBrowser.set(false)
    await vi.advanceTimersByTimeAsync(2000)
  })
  expect(container.querySelector('webview')).toBe(guest)
  expect(rest).toHaveBeenCalledWith(
    '/workspaces/worker/poll',
    expect.objectContaining({
      body: { worker: 'worker', read_protocol: 2, write_protocol: 1, web_protocol: 1, site_reply_protocol: 1, site_publish_protocol: 1, site_editor_protocol: 1, busy: true, takeover: false, account_id: 'account', operator_notices: true, carryover_notices: true, carryover_inbox: true, carryover_drafts: true, carryover_evidence: true, notice_ack: [] },
      owner: workerOwner
    })
  )
  expect(executeBrowser).toHaveBeenCalledTimes(1)
  expect($operationsBrowserActivity.get()).toEqual({
    owner: workerOwner,
    kind: 'publish'
  })
  await act(async () => {
    finish({ state: 'unknown', error: '提交超时' })
  })
  expect(rest).toHaveBeenCalledWith(
    '/worker/ack?business_id=b&topic_id=t',
    expect.objectContaining({ body: { id: 'task', worker: 'worker', result: { state: 'unknown', error: '提交超时' } } })
  )
  expect(host.notify).not.toHaveBeenCalled()
  expect($operationsBrowserActivity.get()).toBeNull()
})

it('opens the operating homepage in the persistent login partition after mounting', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : { command: null })
  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  const guest = container.querySelector('webview')!
  expect(guest.getAttribute('src')).toBe('https://www.xiaohongshu.com/explore')
  expect(guest.getAttribute('partition')).toBe('persist:operations-0102')
})

it('receives batch cancellation during execution and acknowledges it without starting another command', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  let finish!: (value: { state: string }) => void
  vi.mocked(executeBrowser).mockImplementation(() => new Promise(resolve => { finish = resolve }))
  let delivered = false

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll') {
      if (delivered) { return { command: null, cancel_commands: ['task'] } }
      delivered = true

      return { command: { id: 'task', kind: 'publish', payload: {}, expires: Date.now() / 1000 + 120 } }
    }

    return { ok: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    Object.assign(container.querySelector('webview')!, { getURL: () => 'https://www.xiaohongshu.com/explore' })
    await vi.advanceTimersByTimeAsync(3999)
  })
  expect(rest).toHaveBeenCalledWith('/worker/ack?business_id=b&topic_id=t', expect.objectContaining({ body: expect.objectContaining({
    id: 'task', result: expect.objectContaining({ error_code: 'BATCH_CANCELLED', submitted: false })
  }) }))
  await act(async () => { finish({ state: 'submitted' }); await vi.advanceTimersByTimeAsync(1) })
  expect(rest.mock.calls.filter(([path]) => path.includes('/worker/ack'))).toHaveLength(1)
  expect(executeBrowser).toHaveBeenCalledTimes(1)
  expect($operationsBrowserActivity.get()).toBeNull()
})

it('retains the page and login partition when the same owner receives a new API context', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : { command: null })
  const { container, rerender } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  const guest = container.querySelector('webview')!
  guest.setAttribute('src', 'https://www.zhihu.com/')
  rerender(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  expect(container.querySelector('webview')).toBe(guest)
  expect(guest.getAttribute('src')).toBe('https://www.zhihu.com/')
  expect(guest.getAttribute('partition')).toBe('persist:operations-0102')
})

it('shows navigation failure with a recovery action instead of an unexplained blank page', async () => {
  $showOperationsBrowser.set(true)
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : { command: null })
  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  const guest = container.querySelector('webview') as Guest
  guest.loadURL = vi.fn(async () => {})
  guest.executeJavaScript = vi.fn(async () => undefined)

  const error = Object.assign(new Event('did-fail-load'), {
    isMainFrame: true,
    errorCode: -105,
    errorDescription: '无法解析地址'
  })

  act(() => {
    guest.dispatchEvent(error)
  })
  expect(screen.getByRole('alert').textContent).toContain('无法解析地址')
  fireEvent.click(screen.getByRole('button', { name: '重新打开网页' }))
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  expect(guest.loadURL).toHaveBeenCalledWith('https://www.xiaohongshu.com/explore')
  act(() => {
    guest.dispatchEvent(new Event('dom-ready'))
  })
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText('正在加载网页，沿用已保存的登录状态…')).toBeNull()
})

it('updates a hidden platform on a timer without duplicating unchanged login observations', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const order: string[] = []

  const rest = vi.fn(async (path: string, options?: { method?: string; body?: any }) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll') {
      return { command: null }
    }

    if (path === '/worker/takeover?business_id=b&topic_id=t') {
      expect(options?.body.active).toBe(true)
      order.push('pause')

      return { version: 2 }
    }

    if (path === '/policy?business_id=b&topic_id=t') {
      return { version: 1, policy: { enabled: false, paused: false } }
    }

    return { ok: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000)
  })
  const guest = container.querySelector('webview') as Guest
  guest.loadURL = vi.fn(async () => {
    order.push('load')
  })
  await act(async () => {
    $loginRequest.set({
      owner: workerOwner,
      platform: 'zhihu',
      url: 'https://www.zhihu.com/',
      id: 'login'
    })
  })
  await act(async () => { await vi.advanceTimersByTimeAsync(1) })
  expect(order).toEqual(['pause'])
  expect(container.querySelector('webview')).toBe(guest)
  expect(guest.loadURL).not.toHaveBeenCalled()
  const zhihu = container.querySelectorAll('webview')[1] as Guest
  expect(zhihu.getAttribute('src')).toBe('https://www.zhihu.com/')
  expect(zhihu.getAttribute('partition')).toBe(guest.getAttribute('partition'))
  Object.assign(guest, {
    getURL: () => 'https://www.xiaohongshu.com/explore',
    executeJavaScript: vi.fn(async () => ({ state: 'logged_out', account_id: '' }))
  })
  Object.assign(zhihu, {
    getURL: () => 'https://www.zhihu.com/',
    executeJavaScript: vi.fn(async () => ({ state: 'logged_in', account_id: 'zhihu-me' })),
    loadURL: vi.fn()
  })
  await act(async () => {
    guest.dispatchEvent(new Event('dom-ready'))
    zhihu.dispatchEvent(new Event('dom-ready'))
  })
  expect(rest).toHaveBeenCalledWith(
    '/platforms/observe?business_id=b&topic_id=t',
    expect.objectContaining({
      owner: workerOwner,
      body: { manual: true, worker: 'worker', platform: 'zhihu', state: 'logged_in', account_id: 'zhihu-me' }
    })
  )
  vi.mocked(guest.executeJavaScript).mockResolvedValue({ state: 'logged_in', account_id: 'xhs-me' })
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
  const observations = () => rest.mock.calls.filter(([path]) => path.startsWith('/platforms/observe'))
  expect(observations()).toHaveLength(2)
  expect(rest).toHaveBeenCalledWith('/platforms/observe?business_id=b&topic_id=t', expect.objectContaining({
    body: { worker: 'worker', platform: 'xiaohongshu', state: 'logged_in', account_id: 'xhs-me' }
  }))
  fireEvent.click(screen.getByRole('button', { name: '小红书' }))
  expect(screen.getByRole('region', { name: '小红书页面' })).toBeTruthy()
  expect(screen.queryByRole('region', { name: '知乎页面' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '知乎' }))
  expect(screen.getByRole('region', { name: '知乎页面' })).toBeTruthy()
  expect(observations()).toHaveLength(2)
  await act(async () => { $loginRequest.set({ owner: workerOwner, platform: 'zhihu', url: 'https://www.zhihu.com/', id: 'again' }) })
  expect(observations()).toHaveLength(3)
  expect([...container.querySelectorAll('webview')]).toEqual([guest, zhihu])
  expect(zhihu.loadURL).not.toHaveBeenCalled()
  expect(executeBrowser).not.toHaveBeenCalled()
})

it('keeps a background account executing after switching businesses and acknowledges its original topic', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  let finish!: (result: { state: string; error: string }) => void
  vi.mocked(executeBrowser).mockImplementation(() => new Promise(resolve => { finish = resolve }))

  const multiple = {
    ...catalog,
    businesses: [...catalog.businesses, { id: 'other', name: '其他业务', account: 'other-account', archived: 0 }],
    topics: [...catalog.topics, { id: 'other-topic', business_id: 'other', name: '另一个主题', archived: 0 }],
    accounts: [...catalog.accounts, { id: 'other-account', identity: '' }]
  }

  let delivered = false

  const rest = vi.fn(async (path: string, options?: { body?: any }) => {
    if (path === '/workspaces') { return multiple }

    if (path === '/workspaces/worker/poll' && options?.body.account_id === 'account' && !delivered) {
      delivered = true

      return { command: { id: 'owned-command', kind: 'publish', payload: {}, scope: { business_id: 'b', topic_id: 't' }, expires: Date.now() / 1000 + 120 } }
    }

    return { command: null }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    container.querySelectorAll('webview').forEach(guest => Object.assign(guest, { getURL: () => 'https://www.xiaohongshu.com/explore' }))
    await vi.advanceTimersByTimeAsync(1999)
  })
  const guests = [...container.querySelectorAll('webview')]
  expect(guests).toHaveLength(2)
  act(() => chooseScope(host.state.requestOwner.get(), { business_id: 'other', topic_id: 'other-topic' }))
  expect([...container.querySelectorAll('webview')]).toEqual(guests)
  await act(async () => finish({ state: 'confirmed', error: '' }))
  expect(rest).toHaveBeenCalledWith('/worker/ack?business_id=b&topic_id=t', expect.objectContaining({ body: expect.objectContaining({ id: 'owned-command' }) }))
  expect(executeBrowser).toHaveBeenCalledTimes(1)
})

it('quarantines credentials returned by an older directory before the first tab or favicon is created', async () => {
  const resolveFavicon = vi.fn()
  vi.stubGlobal('hermesDesktop', { resolveFavicon })
  const legacy = { id: 'manual-abc', name: '旧书站', url: 'https://reader.example/login?accessToken=OldLinkCanary' }

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {
      return { ...catalog, accounts: [{ ...catalog.accounts[0], manual_platforms: [legacy] }] }
    }

    if (path === '/platforms') { return { worker_online: true, platforms: [] } }

    if (path === '/account/publication-calendar') { return { slots: [], timezone: 'Asia/Shanghai', limit: 1, revision: 0 } }

    return { command: null }
  })

  const ctx = { rest } as unknown as PluginContext
  const { container } = render(<><AccountsPage ctx={ctx} /><OperationsWorker ctx={ctx} /></>)
  await screen.findByRole('button', { name: '旧书站改用首页' })
  expect(JSON.stringify($workspaces.get())).not.toContain('OldLinkCanary')
  expect(container.innerHTML).not.toContain('OldLinkCanary')
  expect(resolveFavicon).not.toHaveBeenCalledWith('https://reader.example')
  expect(screen.queryByRole('button', { name: '旧书站打开／登录' })).toBeNull()
  expect(container.querySelector('webview[src*="reader.example"]')).toBeNull()
  expect(executeBrowser).not.toHaveBeenCalled()
})

it('adds a manual page from Accounts and keeps it isolated from automatic guests', async () => {
  const resolveFavicon = vi.fn()
  vi.stubGlobal('hermesDesktop', { resolveFavicon })
  const page = { id: 'manual-abc', name: '豆瓣', url: 'https://www.douban.com/' }
  let saved: typeof page[] = []

  const rest = vi.fn(async (path: string, options?: { method?: string; body?: { action: string } }) => {
    if (path === '/workspaces' && options?.method === 'POST') {
      saved = options.body?.action === 'remove_platform' ? [] : [page]

      return { manual_platforms: saved }
    }

    if (path === '/workspaces') {
      return { ...catalog, accounts: [{ ...catalog.accounts[0], manual_platforms: saved }] }
    }

    if (path === '/platforms') {return { worker_online: true, platforms: [] }}

    if (path === '/account/publication-calendar') {return { slots: ['10:00'], timezone: 'Asia/Shanghai', limit: 1, revision: 0 }}

    return { command: null }
  })

  const ctx = { rest } as unknown as PluginContext
  const { container } = render(<><AccountsPage ctx={ctx} /><OperationsWorker ctx={ctx} /></>)
  fireEvent.click(await screen.findByRole('button', { name: '添加平台' }))
  fireEvent.change(screen.getByLabelText('平台名称或网址'), { target: { value: '豆瓣' } })
  fireEvent.click(screen.getByRole('button', { name: '确认添加' }))
  const open = await screen.findByRole('button', { name: '豆瓣打开／登录' })
  expect(rest).toHaveBeenCalledWith('/workspaces', expect.objectContaining({
    method: 'POST', body: { action: 'add_platform', business_id: 'b', account_id: 'account', name: '豆瓣', url: page.url }
  }))
  expect(open.parentElement?.querySelector('svg title')?.textContent).toBe('Douban')
  expect(container.querySelector('webview[src="https://www.douban.com/"]')).toBeNull()
  fireEvent.click(open)
  const frame = await screen.findByRole('region', { name: '豆瓣页面' })
  await waitFor(() => expect(frame.querySelector('webview')).toBeTruthy())
  const guest = frame.querySelector('webview') as Guest
  expect(guest.getAttribute('src')).toBe(page.url)
  expect(guest.getAttribute('partition')).not.toBe(container.querySelector('webview')?.getAttribute('partition'))
  guest.executeJavaScript = vi.fn()
  fireEvent(guest, new Event('dom-ready'))
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  await act(async () => { await loadWorkspaces(ctx, workerOwner) })
  const tabs = within(screen.getByRole('navigation', { name: '平台页面' }))
  fireEvent.click(tabs.getByRole('button', { name: '小红书' }))
  expect(tabs.getByRole('button', { name: '豆瓣' }).querySelector('svg title')?.textContent).toBe('Douban')
  expect(resolveFavicon).not.toHaveBeenCalled()
  fireEvent.click(tabs.getByRole('button', { name: '豆瓣' }))
  expect(screen.getByRole('region', { name: '豆瓣页面' }).querySelector('webview')).toBe(guest)
  expect(rest.mock.calls.some(([path]) => path.startsWith('/worker/takeover'))).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: '移除豆瓣' }))
  fireEvent.click(screen.getByRole('button', { name: '移除' }))
  await waitFor(() => expect(guest.isConnected).toBe(false))
  await act(async () => { await loadWorkspaces(ctx, workerOwner) })
  expect(screen.queryByRole('button', { name: '豆瓣打开／登录' })).toBeNull()
  expect(tabs.queryByRole('button', { name: '豆瓣' })).toBeNull()
  expect(screen.getByRole('region', { name: '小红书页面' })).toBeTruthy()
})

it('loads other platform pages only on demand and recovers the failed platform without replacing its siblings', async () => {
  vi.useFakeTimers()
  let id = 0
  vi.stubGlobal('crypto', { randomUUID: () => `id-${++id}`, subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  $showOperationsBrowser.set(true)
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : { command: null })
  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
  const first = container.querySelector('webview')!
  expect(container.querySelectorAll('webview')).toHaveLength(1)

  const pages = [
    ['知乎', 'https://www.zhihu.com/'],
    ['B 站', 'https://www.bilibili.com/'],
    ['微信公众号后台', 'https://mp.weixin.qq.com/'],
    ['抖音', 'https://www.douyin.com/']
  ]

  for (const [name, url] of pages) {
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name }))
      await vi.advanceTimersByTimeAsync(1)
    })
    const guest = container.querySelectorAll('webview')[pages.findIndex(p => p[0] === name) + 1] as Guest
    expect(guest.getAttribute('src')).toBe(url)
    expect(screen.getByRole('region', { name: `${name}页面` })).toBeTruthy()
    Object.assign(guest, { getURL: () => url, loadURL: vi.fn(async () => {}) })
  }

  const guests = [...container.querySelectorAll('webview')]
  expect(guests).toHaveLength(5)
  const douyin = guests[4] as Guest
  act(() => douyin.dispatchEvent(new Event('did-stop-loading')))
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: '打开抖音／登录' })) })
  expect(douyin.loadURL).not.toHaveBeenCalled()
  act(() => douyin.dispatchEvent(Object.assign(new Event('did-fail-load'), {
    isMainFrame: true, errorCode: -105, errorDescription: '连接失败'
  })))
  expect(screen.getByRole('alert').textContent).toContain('连接失败')
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: '重新打开网页' })) })
  expect(douyin.loadURL).toHaveBeenCalledWith('https://www.douyin.com/')
  expect([...container.querySelectorAll('webview')]).toEqual(guests)
  expect(guests[0]).toBe(first)
  fireEvent.click(screen.getByRole('button', { name: '知乎' }))
  expect(screen.queryByRole('alert')).toBeNull()
  expect(rest.mock.calls.filter(([path]) => path === '/workspaces/worker/poll')).toHaveLength(1)
})


it('acknowledges a stable login interruption and ignores a late old execution result', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  let finish!: (value: any) => void
  vi.mocked(executeBrowser).mockImplementation(() => new Promise(resolve => { finish = resolve }))
  let delivered = false

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll') {
      if (!delivered) {
        delivered = true

        return { command: { id: 'login-task', kind: 'inbox', payload: { kind: 'reply', account_id: 'me' }, expires: Date.now() / 1000 + 120 } }
      }

      return { command: null }
    }

    return { ok: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    Object.assign(container.querySelector('webview')!, { getURL: () => 'https://www.xiaohongshu.com/explore',
      executeJavaScript: async () => ({ state: 'logged_out', account_id: '' }) })
    await vi.advanceTimersByTimeAsync(1999)
  })
  await act(async () => { container.querySelector('webview')!.dispatchEvent(new Event('dom-ready')); await vi.advanceTimersByTimeAsync(1) })
  const acknowledgements = () => rest.mock.calls.filter(([path]) => path.startsWith('/worker/ack?'))
  expect(acknowledgements()).toHaveLength(0)
  await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
  expect(acknowledgements()).toHaveLength(1)
  expect(rest).toHaveBeenCalledWith(expect.stringContaining('/worker/ack'), expect.objectContaining({
    body: { id: 'login-task', worker: 'worker', result: expect.objectContaining({ error_code: 'AUTH_REQUIRED', state: 'blocked', submitted: false }) }
  }))
  await act(async () => { finish({ state: 'confirmed' }); await vi.advanceTimersByTimeAsync(1) })
  expect(acknowledgements()).toHaveLength(1)
})

it('跨日提醒重复投递只显示一次，主动打开同业务另一主题的清单', async () => {
  vi.useFakeTimers()

  const receipt = {
    id: 'one-reminder', message: '书店 · 跨日待核对 3 条', carryover_day: '2026-11-04',
    scope: { business_id: 'b', topic_id: 'other' }
  }

  const bodies: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path === '/workspaces') {return catalog}

    if (path === '/workspaces/worker/poll') {
      bodies.push(options!.body!)

      return { command: null, operator_notices: [receipt] }
    }

    return {}
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await showReadyWorker()
  await act(async () => { await vi.advanceTimersByTimeAsync(4100) })
  expect(host.notify).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ message: receipt.message }))
  expect(host.navigate).not.toHaveBeenCalled()
  expect(executeBrowser).not.toHaveBeenCalled()
  expect(bodies.at(-1)).toMatchObject({ carryover_notices: true, carryover_inbox:true, notice_ack: [receipt.id] })
  const reminder = vi.mocked(host.notify).mock.calls[0][0]
  reminder.action!.onClick()
  expect(host.navigate).toHaveBeenCalledExactlyOnceWith(
    '/cron?tab=history&historyView=operations.unverified&carryover=2026-11-04&business_id=b&topic_id=other'
  )
  act(() => route.set({ connectionId: 'local', profile: 'other' }))
  reminder.action!.onClick()
  expect(host.navigate).toHaveBeenCalledTimes(1)
})

it('identifies an unavailable topic in the owning account until its next successful heartbeat', async () => {
  vi.useFakeTimers()
  const active = { ...catalog, current_business_id: 'b', run_epoch: 3 }
  const issues = { business_id: 'b', epoch: 3, topics: [{ topic_id: 't', reason: 'storage' }] }
  let heartbeat: typeof issues | undefined = issues

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return active }

    return { command: null, heartbeat_issues: heartbeat, heartbeat_topics: heartbeat ? [] : ['t'] }
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await showReadyWorker()
  expect(screen.getByText(/「主题」暂时无法刷新/).textContent).toContain('目录权限')
  heartbeat = { ...issues, epoch: 2 }
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(screen.queryByText(/暂时无法刷新/)).toBeNull()
  heartbeat = { ...issues, topics: [{ topic_id: 't', reason: 'configuration' }] }
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(screen.getByText(/「主题」暂时无法刷新/).textContent).toContain('主题设置')
  heartbeat = { ...issues, topics: [{ topic_id: 't', reason: 'busy' }] }
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(screen.getByText(/「主题」暂时无法刷新/).textContent).toContain('数据库正忙')
  expect(screen.queryByText(/请检查主题设置/)).toBeNull()
  heartbeat = undefined
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(screen.queryByText(/暂时无法刷新/)).toBeNull()
  expect(screen.getByText('执行窗口已连接，等待任务')).toBeTruthy()
})

it.each([false, true])('clears a temporary poll failure after recovery and preserves manual control (%s)', async manual => {
  vi.useFakeTimers()
  const previous = manual ? /网页正在人工接管/ : '执行窗口已连接，等待任务'
  let busy = false

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll' && busy) { throw new Error('共享运营库暂时繁忙') }

    return { command: null, takeover: { owned: manual, held: manual } }
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await showReadyWorker()
  expect(screen.getByText(previous)).toBeTruthy()
  busy = true
  await act(async () => { await vi.advanceTimersByTimeAsync(4100) })
  expect(screen.getByText(/共享运营库暂时繁忙/)).toBeTruthy()
  expect(screen.queryByText(previous)).toBeNull()
  busy = false
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(screen.queryByText(/共享运营库暂时繁忙/)).toBeNull()
  expect(screen.getByText(previous)).toBeTruthy()
})

it('shows an idle connection after a successful heartbeat instead of waiting for a command', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : { command: null })
  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
  expect(screen.getByText('执行窗口已连接，等待任务')).toBeTruthy()
  expect(screen.queryByText('等待连接')).toBeNull()
})

// Web Crypto completes outside the fake clock, before each guest is attached.
function mountedGuest(container: HTMLElement, selector: string) {
  return vi.waitFor(async () => {
    await act(async () => { await vi.advanceTimersByTimeAsync(500) })
    const page = container.querySelector(selector) as Guest
    expect(page).toBeTruthy()

    return page
  }, { timeout: 3000 })
}

it('routes a manual sync to the embedded Weibo tab with the saved account partition', async () => {
  vi.useFakeTimers()
  const page = { id: 'manual-legacy', name: '微博', url: 'https://www.weibo.com/home' }
  const account = { ...catalog.accounts[0], manual_platforms: [page] }

  const command = { id: 'sync', kind: 'account', expires: Date.now() / 1000 + 300,
    payload: { readonly_inventory: 'weibo_notifications', policy_version: 7, notification_sources: ['reply'] } }

  let claimed = false

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return { ...catalog, accounts: [account] } }

    if (path === '/workspaces/worker/poll' && !claimed) {
      claimed = true

      return { command }
    }

    if (path.startsWith('/policy?')) {
      return { version: 7, policy: { enabled: true, notification_platforms: ['weibo'], modules: { dm: true }, receive: { reply: true } } }
    }

    return { command: null }
  })

  $showOperationsBrowser.set(true)
  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  const weibo = await mountedGuest(container, 'webview[src="https://weibo.com/"]')
  const primary = container.querySelector('webview') as Guest
  const key = JSON.stringify({ profile: 'one', connectionId: 'local', account: 'account', manualSite: 'https://www.weibo.com' })
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(key))
  expect(weibo.getAttribute('partition')).toBe('persist:operations-' + Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join(''))
  expect(screen.getAllByRole('button', { name: '微博' })).toHaveLength(1)
  expect(screen.getByRole('button', { name: '小红书' }).getAttribute('aria-pressed')).toBe('true')
  primary.loadURL = vi.fn()
  Object.assign(weibo, { getURL: () => 'https://weibo.com/', executeJavaScript: vi.fn(async () => ({ state: 'unknown' })), loadURL: vi.fn(async () => {}) })
  await act(async () => {
    weibo.dispatchEvent(new Event('dom-ready'))
  })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(500)
  })
  expect(weibo.loadURL).toHaveBeenCalledWith('https://weibo.com/comment/inbox')
  expect(primary.loadURL).not.toHaveBeenCalled()
})

it('keeps login sync alive through a slow or failed wake check without claiming ordinary work', async () => {
  vi.useFakeTimers()
  const state = vi.fn(async () => ({ epoch: 'wake', suspended: false, slept: true, entries: [] }))
  vi.stubGlobal('hermesDesktop', { browserPower: { state, onChange: () => () => {} } })
  let finish!: (response: { state: string; detail: string }) => void
  const probe = new Promise(resolve => { finish = resolve })
  let online = false
  let topics = ['other']
  let ready = false

  const rest = vi.fn(async (path: string, options?: { body: Record<string, unknown> }) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/revalidate') {
      return ready ? { state: 'ready', detail: '账号已确认' } : probe
    }

    if (path === '/workspaces/worker/poll') {
      if (!online) { throw new Error('连接中断') }

      return { command: null, heartbeat_topics: topics }
    }

    return { ok: true }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  const advance = async (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  const guest = await mountedGuest(container, 'webview')
  Object.assign(guest, { getURL: () => 'https://www.xiaohongshu.com/explore',
    executeJavaScript: async () => ({ state: 'logged_in', account_id: 'me' }) })
  await act(async () => { guest.dispatchEvent(new Event('dom-ready')) })
  const calls = (prefix: string) => rest.mock.calls.filter(([path]) => path.startsWith(prefix))
  const polls = () => calls('/workspaces/worker/poll')
  await advance(4000)
  expect(calls('/platforms/observe')).toHaveLength(0)
  expect(calls('/workspaces/worker/revalidate')).toHaveLength(0)
  online = true
  await advance(4000)
  expect(calls('/platforms/observe')).toHaveLength(0)
  expect(calls('/workspaces/worker/revalidate')).toHaveLength(0)
  topics = ['t']
  await advance(20000)
  expect(calls('/workspaces/worker/revalidate')).toHaveLength(1)
  expect(calls('/platforms/observe')).toHaveLength(1)
  const pending = polls().length
  expect(pending).toBeGreaterThan(7)
  finish({ state: 'failed', detail: '账号重验未通过' })
  await advance(18000)
  expect(polls().length).toBeGreaterThan(pending + 5)

  for (const [, options] of polls()) {
    expect(options?.body).toMatchObject({ busy: true, wake_only: true })
  }

  expect(calls('/workspaces/worker/revalidate')).toHaveLength(1)
  ready = true
  fireEvent.click(screen.getByRole('button', { name: '重试账号检查', hidden: true }))
  await advance(4000)
  expect(polls().at(-1)?.[1]?.body.busy).toBe(false)
  expect(polls().at(-1)?.[1]?.body.wake_only).toBeUndefined()
  expect(executeBrowser).not.toHaveBeenCalled()
})

it('waits for the startup route and keeps the login worker and guest through reconnect', async () => {
  vi.useFakeTimers()
  let serial = 0
  vi.stubGlobal('crypto', { randomUUID: () => 'worker-' + ++serial, subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  const owner = { connectionId: 'local', profile: 'one' }
  const pending = { connectionId: null, profile: 'one' }
  const command = { id: 'login-test', kind: 'account', payload: {}, expires: Date.now() / 1000 + 120 }
  let deliver = false

  const rest = vi.fn(async (path: string, _options: { owner: typeof pending | typeof owner; body?: { worker: string } }) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll' && deliver) {
      deliver = false

      return { command }
    }

    return { command: null }
  })

  gateway.set('connecting')
  route.set(pending)
  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)

  await act(async () => { await vi.advanceTimersByTimeAsync(16000) })
  expect(container.querySelector('webview')).toBeNull()
  expect(rest).not.toHaveBeenCalled()
  act(() => route.set(owner))
  act(() => gateway.set('open'))
  await act(async () => { await vi.advanceTimersByTimeAsync(1) })
  const guest = container.querySelector('webview') as Guest

  Object.assign(guest, {
    getURL: () => 'https://www.xiaohongshu.com/explore',
    executeJavaScript: async () => ({ state: 'logged_in', account_id: 'mine' })
  })
  await act(async () => {
    guest.dispatchEvent(new Event('dom-ready'))
    await vi.advanceTimersByTimeAsync(2100)
  })
  const login = rest.mock.calls.find(([path]) => path.startsWith('/platforms/observe'))?.[1].body

  expect(login).toMatchObject({ state: 'logged_in', worker: expect.any(String) })
  act(() => { gateway.set('closed'); route.set(pending) })
  await act(async () => { await vi.advanceTimersByTimeAsync(2200) })
  act(() => { route.set(owner); gateway.set('open') })
  vi.mocked(executeBrowser).mockResolvedValueOnce({ state: 'confirmed' })
  deliver = true
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect([...container.querySelectorAll('webview')]).toEqual([guest])
  expect(rest.mock.calls.every(([, options]) => options.owner.connectionId === 'local')).toBe(true)
  expect(executeBrowser).toHaveBeenCalledOnce()
  expect(vi.mocked(executeBrowser).mock.calls[0][1]).toBe(guest)
  expect(vi.mocked(executeBrowser).mock.calls[0][5]).toBe(login?.worker)
})

it('retires an untagged legacy route and ignores a late claim after explicit routing', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('crypto', { randomUUID: () => 'worker', subtle: { digest: async () => new Uint8Array([1, 2]).buffer } })
  route.set({ connectionId: null, profile: 'one' })
  let resolveClaim!: (result: unknown) => void

  const rest = vi.fn(async (path: string, options: { owner: { connectionId: string | null } }) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll' && !options.owner.connectionId) {
      return new Promise(resolve => { resolveClaim = resolve })
    }

    return { command: null }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)

  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  const legacy = container.querySelector('webview')!

  expect(legacy.isConnected).toBe(true)
  act(() => route.set({ connectionId: 'local', profile: 'one' }))
  await act(async () => {
    resolveClaim({ command: { id: 'stale', kind: 'account', payload: {}, expires: Date.now() / 1000 + 120 } })
    await vi.advanceTimersByTimeAsync(4200)
  })
  expect(legacy.isConnected).toBe(false)
  expect(container.querySelectorAll('webview')).toHaveLength(1)
  expect(executeBrowser).not.toHaveBeenCalled()
  expect(rest.mock.calls.filter(([path, options]) => path === '/workspaces/worker/poll' && !options.owner.connectionId)).toHaveLength(1)
})

it('correlates a background claim with its guest after the active connection changes', async () => {
  vi.useFakeTimers()
  const { createHash, randomUUID } = await import('node:crypto')
  vi.stubGlobal('crypto', { randomUUID, subtle: {
    digest: async (_algorithm: string, input: Uint8Array) => new Uint8Array(createHash('sha256').update(input).digest()).buffer
  } })
  const record = vi.fn(async (_row: Record<string, unknown>) => undefined)
  vi.stubGlobal('hermesDesktop', { loginDiagnostics: { record } })

  const owner = route
  const initial = owner.get()
  owner.set({ connectionId: 'named-source', profile: 'private-profile' })
  const command = { id: 'a'.repeat(32), kind: 'account', payload: { run_id: 'b'.repeat(32) }, expires: Date.now() / 1000 + 120 }
  let delivered = false

  const rest = async (path: string, options: { owner: { connectionId: string | null } }) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll' && options.owner.connectionId === 'named-source' && !delivered) {
      delivered = true

      return { command }
    }

    return { command: null }
  }

  vi.mocked(executeBrowser).mockImplementationOnce(async (_cmd, _guest, _api, _sleep, _trace, _worker, context) => {
    context!.login.begin('account')
    context!.observe('logged_out', '', 'monitor')

    return { state: 'blocked', error: 'AUTH_REQUIRED' }
  })
  const { container, unmount } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)

  try {
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    await act(async () => { owner.set({ connectionId: 'local', profile: 'private-profile' }) })
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    const guests = container.querySelectorAll('webview')
    expect(guests).toHaveLength(2)
    guests.forEach((guest, index) => Object.assign(guest, {
      getURL: () => 'https://www.xiaohongshu.com/explore', getWebContentsId: () => index + 2,
      executeJavaScript: async () => index === 0 ? { state: 'logged_out', account_id: '' } : { state: 'logged_in', account_id: 'private-user' }
    }))
    await act(async () => {
      guests.forEach(guest => guest.dispatchEvent(new Event('dom-ready')))
      await vi.advanceTimersByTimeAsync(2100)
    })
  } finally {
    unmount()
    owner.set(initial)
  }

  await vi.advanceTimersByTimeAsync(1)
  const rows = record.mock.calls.map(([row]) => row)
  const pages = rows.filter(row => row.phase === 'dom_ready')
  expect(pages).toHaveLength(2)
  const [old, current] = pages
  expect(old).toMatchObject({ active_owner: false, connection: 'named', profile: 'named',
    account_hash: expect.stringMatching(/^[a-f0-9]{12}$/), worker_hash: expect.any(String) })
  expect(current).toMatchObject({ active_owner: true, connection: 'local', account_hash: old.account_hash,
    profile_hash: old.profile_hash, renderer_id: old.renderer_id })
  expect(current.worker_hash).not.toBe(old.worker_hash)
  expect(current.partition).not.toBe(old.partition)
  const events = rows.filter(row => row.worker_hash === old.worker_hash && row.source === 'worker')
  expect(events.map(row => row.event)).toEqual(['WORKER_STARTED', 'WORKER_ACTIVE_CHANGED', 'WORKER_CLAIM', 'WORKER_EXECUTE', 'WORKER_STOPPED'])

  for (const row of events.slice(2, 4)) {
    expect(row).toMatchObject({ active_owner: false, guest_id: 2, command_id: command.id,
      run_id: command.payload.run_id, partition: old.partition })
  }

  expect(rows).toContainEqual(expect.objectContaining({
    event: 'LOGIN_ABORT', source: 'monitor', error_code: 'AUTH_REQUIRED', active_owner: false,
    command_id: command.id, worker_hash: old.worker_hash, partition: old.partition, account_hash: current.account_hash
  }))
  expect(JSON.stringify(rows)).not.toMatch(/private-profile|private-user|account_id/)
})

it.each(['current', 'wrong', 'lost'])('fences a %s read attempt and returns its proof to the owning topic', async session => {
  vi.useFakeTimers()
  const read_attempt = { id: 'attempt', endpoint_id: 'endpoint', generation: 7 }

  const command = { id: 'read', kind: 'account', intent: 'content.collect', read_attempt,
    scope: { business_id: 'b', topic_id: 'selected' }, expires: Date.now() / 1000 + 60,
    payload: { readonly_inventory: 'xiaohongshu_collection', operation: 'search', keyword: '咖啡' } }

  const result = { ready: true, account_id: 'me', urls: [] }
  let finish!: (value: typeof result) => void
  vi.mocked(executeBrowser).mockImplementation(() => session === 'lost'
    ? new Promise<typeof result>(resolve => { finish = resolve })
    : Promise.resolve(result))
  let active = false
  let delivered = false

  const rest = vi.fn(async (path: string, options?: { body?: { read_protocol?: number; busy?: boolean } }) => {
    if (path === '/workspaces') { return catalog }

    if (path !== '/workspaces/worker/poll') { return { ok: true } }
    const changed = session === 'wrong' || (delivered && session === 'lost')
    const info = { read_endpoint: { id: 'endpoint', generation: changed ? 8 : 7, ready: true } }

    if (active && !delivered && !options?.body?.busy && options?.body?.read_protocol === 2) {
      delivered = true

      return { ...info, command }
    }

    return { ...info, command: null }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  const guest = await mountedGuest(container, 'webview')
  Object.assign(guest, { getURL: () => 'https://www.xiaohongshu.com/explore' })
  active = true
  await act(async () => { await vi.advanceTimersByTimeAsync(4200) })
  expect(executeBrowser).toHaveBeenCalledTimes(session === 'wrong' ? 0 : 1)

  if (session === 'lost') {
    await act(async () => { finish(result) })
    expect(rest.mock.calls.filter(([path]) => path.startsWith('/worker/ack'))).toHaveLength(1)
  }

  const failure = { submitted: false, ...(session === 'lost' ? { error_code: 'READ_SESSION_ENDED' } : {}) }
  expect(rest).toHaveBeenCalledWith('/worker/ack?business_id=b&topic_id=selected', expect.objectContaining({
    body: expect.objectContaining({ id: 'read', read_attempt, result: session === 'current' ? result : expect.objectContaining(failure) })
  }))
})

const readyPoll = { command: null, read_endpoint: { ready: true, generation: 1, id: 'lesson-window' } }

it('keeps manual browsing available while waiting for the first ready heartbeat and drops stale lessons', async () => {
  vi.useFakeTimers()
  const page = { id: 'manual-start', name: '演练书站', url: 'https://books.example/' }

  const state = { ...catalog, current_business_id: 'b', run_epoch: 8,
    accounts: [{ ...catalog.accounts[0], manual_platforms: [page] }] }

  const endpoint = { ...readyPoll.read_endpoint, ready: false }
  const requests: string[] = []

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return state }

    if (path === '/workspaces/worker/poll') { return { command: null, read_endpoint: { ...endpoint } } }

    if (path.startsWith('/workspaces/search-lesson')) {
      requests.push(path)

      return { origin: 'https://books.example', revision: 0, session: 'b'.repeat(64) }
    }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await mountedGuest(container, 'webview')
  act(() => { $loginRequest.set({ owner: workerOwner, platform: page.id, url: page.url, openOnly: true, id: 'manual' }) })
  const guest = await mountedGuest(container, 'webview[src="https://books.example/"]')
  const panel = within(screen.getByRole('region', { name: '演练书站页面' }))
  const start = () => panel.queryByRole('button', { name: '学习搜索' })
  const poll = () => act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(panel.getByText(/等待运营窗口就绪/)).toBeTruthy()
  expect(start()).toBeNull()
  await poll()
  expect(start()).toBeNull()
  endpoint.ready = true
  await poll()
  expect(requests).toHaveLength(0)
  await act(async () => { fireEvent.click(start()!) })
  expect(panel.getByRole('button', { name: '查找搜索入口' })).toBeTruthy()
  await poll()
  expect(start()).toBeNull()
  endpoint.generation++
  await poll()
  expect(start()).toBeTruthy()
  endpoint.ready = false
  await poll()
  expect(start()).toBeNull()
  expect(panel.getByText(/等待运营窗口就绪/)).toBeTruthy()
  expect(requests).toHaveLength(1)
  expect(guest.isConnected).toBe(true)
})

it.each([
  { mode: 'list', path: '/find', parameter: 'q', layout: 'list' },
  { mode: 'posts-list', path: '/find', parameter: 'q', layout: 'posts-list' },
  { mode: 'directory', path: '/forum/posts/find', parameter: 'q', layout: 'list', hint: /请保持栏目搜索框可见/ },
  { mode: 'changed-form', path: '/forum/posts/find', parameter: 'q', layout: 'list', hint: /请保持栏目搜索框可见/ },
  { mode: 'home-search', path: '/', parameter: 's', layout: 'region-list', hint: /请保持首页搜索框可见/ }
])('teaches only the selected topic, validates twice and revokes $mode without closing the manual page', async ({ mode, path, parameter, layout, hint }) => {
  const page = { id: 'manual-library', name: '公开书库', url: 'https://books.example/' }
  const selected = { business_id: 'b', topic_id: 'topic2' }

  const state = {
    ...catalog, current_business_id: 'b', run_epoch: 8, selection: selected,
    topics: [...catalog.topics, { id: 'topic2', name: '图书', business_id: 'b', archived: 0 }],
    accounts: [{ ...catalog.accounts[0], manual_platforms: [page] }]
  }

  const origin = 'https://books.example'
  const rule = { path, parameter, layout }
  const destination = origin + rule.path + '?' + rule.parameter + '='
  let passes = 0
  const actions: string[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path === '/workspaces') { return state }

    if (path === '/workspaces/worker/poll') { return readyPoll }

    if (!path.startsWith('/workspaces/search-lesson')) { return { command: null } }
    expect(path).toBe('/workspaces/search-lesson?business_id=b&topic_id=topic2')
    const body = options!.body!
    expect(body).toMatchObject({ epoch: 8, account: 'account', site: page.id })
    const action = String(body.action)
    actions.push(action)

    if (action === 'status' || action === 'disable') { return { origin, rule: null, passes: 0, revision: 0, session: 'a'.repeat(64) } }

    if (action === 'save') { expect(body.rule).toEqual(rule) }

    if (action === 'finish' && passes < 2) { passes++ }

    return { origin, rule, passes, revision: passes + 1, attempt: 'attempt', guard_version: 1, session: 'a'.repeat(64),
      phase: body.phase, expires: Date.now() / 1000 + 5 }
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await waitFor(() => expect(Object.values($workspaces.get())[0]?.selected).toEqual(selected))
  act(() => { $loginRequest.set({ owner: workerOwner, platform: page.id, url: page.url, openOnly: true, id: 'books' }) })
  const frame = await screen.findByRole('region', { name: '公开书库页面' })
  await waitFor(() => expect(frame.querySelector('webview')).toBeTruthy())
  const guest = frame.querySelector('webview') as Guest
  let url = destination + 'demo'
  guest.getURL = () => url
  const observation = () => ({ layout, ids: ['post_' + passes] })
  const grouped = layout === 'posts-list'
  guest.executeJavaScript = vi.fn()

  if (grouped) {
    const choices = { choices: ['articles-article', 'posts-list'] }
    vi.mocked(guest.executeJavaScript).mockResolvedValueOnce(choices).mockResolvedValueOnce(choices)
      .mockResolvedValueOnce(observation())
  }

  vi.mocked(guest.executeJavaScript).mockResolvedValueOnce(observation())

  if (!grouped) {
    vi.mocked(guest.executeJavaScript).mockResolvedValueOnce(mode === 'changed-form' ? { missingEntry: true } : observation())
  }

  for (let trial = 0; trial < 3; trial++) {
    vi.mocked(guest.executeJavaScript).mockResolvedValueOnce({ safe: true }).mockResolvedValueOnce({ safe: true })
      .mockImplementationOnce(async () => observation())
  }

  guest.loadURL = vi.fn(async next => { url = next })
  fireEvent(guest, new Event('dom-ready'))
  const panel = within(frame)
  fireEvent.click(await panel.findByRole('button', { name: '学习搜索' }, { timeout: 5000 }))
  const inspect = await panel.findByRole('button', { name: '识别当前结果页' })
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  fireEvent.click(inspect)

  if (grouped) {
    await panel.findByRole('button', { name: '「文章」中的文章卡片' })
    expect(panel.queryByRole('button', { name: '确认步骤' })).toBeNull()
    fireEvent(guest, new Event('did-navigate-in-page'))
    expect(panel.queryByRole('button', { name: '「帖子」中的列表' })).toBeNull()
    fireEvent.click(panel.getByRole('button', { name: '识别当前结果页' }))
    fireEvent.click(await panel.findByRole('button', { name: '「帖子」中的列表' }))
    expect(actions).not.toContain('save')
  }

  const approve = await panel.findByRole('button', { name: '确认步骤' })

  if (hint) { expect(panel.getByText(hint)).toBeTruthy() }
  fireEvent.click(approve)
  expect(guest.loadURL).not.toHaveBeenCalled()

  if (mode === 'changed-form') {
    await panel.findByRole('alert')
    expect(actions).not.toContain('save')
    expect(panel.queryByRole('button', { name: '确认步骤' })).toBeNull()

    return
  }

  for (const [index, word] of ['coffee', 'tea', 'milk'].entries()) {
    const input = await panel.findByLabelText('搜索关键词')
    const count = actions.length
    fireEvent.change(input, { target: { value: 'PIN 9071' } })
    fireEvent.click(panel.getByRole('button', { name: index < 2 ? '允许本次试跑' : '仅搜索一次' }))
    expect(actions).toHaveLength(count)
    expect(guest.loadURL).toHaveBeenCalledTimes(index)
    expect(input.getAttribute('autocomplete')).toBe('off')
    fireEvent.change(input, { target: { value: word } })
    fireEvent.click(panel.getByRole('button', { name: index < 2 ? '允许本次试跑' : '仅搜索一次' }))
    await waitFor(() => expect(guest.loadURL).toHaveBeenCalledWith(destination + word))
    await waitFor(() => expect((input as HTMLInputElement).value).toBe(''))
  }

  fireEvent.click(panel.getByRole('button', { name: '停用并删除规则' }))
  fireEvent.click(await screen.findByRole('button', { name: '删除全部版本' }))
  await panel.findByText(/规则已删除/)
  expect(actions).toEqual([...Array(grouped ? 5 : 3).fill('status'), 'save', ...Array(3).fill(['begin', 'gate', 'gate', 'finish']).flat(), 'disable'])
  expect(guest.isConnected).toBe(true)
  expect(executeBrowser).not.toHaveBeenCalled()
})

it.each([
  ['post', 'article', 1, true],
  ['post', 'article', 1, false],
  ['zh-Hant/article', 'article', 1, false],
  ['ja/post', 'article-body', 2, false]
] as const)('keeps a preview local until confirmation for the exact %s path (%s v%d, navigated %s)', async (route, layout, protocol, navigated) => {
  const origin = 'https://public.example'
  const page = { id: 'manual-reading', name: '公共文库', url: origin + '/' }
  const selected = { business_id: 'b', topic_id: 't' }

  const state = { ...catalog, current_business_id: 'b', run_epoch: 8, selection: selected,
    accounts: [{ ...catalog.accounts[0], manual_platforms: [page] }] }

  const rule = { path: '/find', parameter: 'q', layout: 'list' }
  const article = { protocol, version: 1, passes: 2, rule: { route, layout }, supports_open: true }
  const articlePath = '/' + route + '/demo'
  const saved = { origin, rule, passes: 2, revision: 6, session: 'b'.repeat(64), article }
  const events: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path === '/workspaces') { return state }

    if (path === '/workspaces/worker/poll') { return readyPoll }

    if (!path.startsWith('/workspaces/search-lesson')) { return { command: null } }
    const body = options!.body!
    events.push(body)

    if (body.action === 'finish') {
      expect(body.links).toEqual(['plain'])

      if (navigated) {guest.dispatchEvent(new Event('did-navigate-in-page'))}

      return { ...saved, article_choices: [{ index: 0 }] }
    }

    if (body.action === 'article_begin') {
      return { ...saved, attempt: 'read', expires: Date.now() / 1000 + 5, mode: body.mode }
    }

    if (body.action === 'article_finish') {
      return { ...saved, preview: 'review-this', trial_available: protocol === 2, byline_available: protocol === 2 }
    }

    if (body.action === 'article_byline_begin') {
      return { ...saved, attempt: 'byline', expires: Date.now() / 1000 + 5, mode: 'read', challenge: 'a'.repeat(32) }
    }

    if (body.action === 'article_byline_finish') {
      return { ...saved, web_check: {state:'same', observed_at:'2026-12-21T04:00:00Z', byline:{author:'different',day:'same'}} }
    }

    if (body.action === 'article_compare') {
      return { ...saved, web_check: { state: 'same', observed_at: '2026-12-21T04:00:00Z' } }
    }

    if (body.action === 'article_save') { return { ...saved, source_id: 'article-id' } }

    return { ...saved, attempt: 'one-search', guard_version: 1, phase: body.phase, expires: Date.now() / 1000 + 5 }
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await waitFor(() => expect(Object.values($workspaces.get())[0]?.selected).toEqual(selected))
  act(() => { $loginRequest.set({ owner: workerOwner, platform: page.id, url: page.url, openOnly: true, id: 'public' }) })
  const frame = await screen.findByRole('region', { name: '公共文库页面' })
  await waitFor(() => expect(frame.querySelector('webview')).toBeTruthy())
  const guest = frame.querySelector('webview') as Guest
  const panel = within(frame)
  const text = '这篇公开文章只在本机显示，直到用户明确选择把它加入资料库。'
  let url = origin + '/'
  guest.getURL = () => url
  guest.loadURL = vi.fn(async next => { url = next })
  guest.executeJavaScript = vi.fn().mockResolvedValueOnce({ safe: true }).mockResolvedValueOnce({ safe: true })
    .mockResolvedValueOnce({ layout: 'list', ids: [route.replace('/', '-') + '_demo'], links: ['plain'] })
    .mockResolvedValue({ layout, title: '公开文章', text })
  fireEvent(guest, new Event('dom-ready'))
  fireEvent.click(await panel.findByRole('button', { name: '学习搜索' }, { timeout: 5000 }))
  fireEvent.change(await panel.findByLabelText('搜索关键词'), { target: { value: '咖啡' } })
  fireEvent.click(panel.getByRole('button', { name: '仅搜索一次' }))
  await panel.findByRole('button', { name: '仅预览当前正文' })

  expect(Boolean(panel.queryByRole('button', { name: '打开结果 1' }))).toBe(!navigated)

  if (protocol === 2) { expect(panel.getByText(/文章页头和单独标记的正文区/)).toBeTruthy() }
  url = origin + articlePath
  fireEvent(guest, new Event('did-start-navigation'))
  expect(panel.queryByRole('button', { name: '打开结果 1' })).toBeNull()
  fireEvent.click(panel.getByRole('button', { name: '仅预览当前正文' }))
  await panel.findByText(text)
  expect(JSON.stringify(events)).not.toContain(text)
  fireEvent(guest, new Event('did-navigate-in-page'))
  expect(panel.queryByText(text)).toBeNull()
  expect(panel.queryByRole('button', { name: '与已登记样稿核对' })).toBeNull()
  fireEvent.click(panel.getByRole('button', { name: '仅预览当前正文' }))
  await panel.findByText(text)

  if (protocol === 2) {
    expect(panel.getByRole('button', { name: '同时核对公开署名和日期' })).toBeTruthy()
    fireEvent.click(panel.getByRole('button', { name: '与已登记样稿核对' }))
    await panel.findByText(/标题和正文与登记样稿一致/)
    expect(panel.queryByText(text)).toBeNull()
    const comparisons = events.filter(event => event.action === 'article_compare')
    expect(comparisons).toEqual([expect.objectContaining({
      session: saved.session, preview: 'review-this', path: articlePath, search: 'one-search'
    })])
    expect(JSON.stringify(comparisons)).not.toContain(text)
    expect(comparisons[0]).not.toHaveProperty('title')
    expect(events.some(event => event.action === 'article_save')).toBe(false)
    expect(events.some(event => event.action === 'article_byline_begin')).toBe(false)
    fireEvent.click(panel.getByRole('button', { name: '仅预览当前正文' }))
    await panel.findByText(text)
    const digest = events.find(event => event.action === 'article_finish')!.digest
    vi.mocked(guest.executeJavaScript).mockResolvedValueOnce({
      layout, digest, author: 'd'.repeat(64), published: '2026-01-10T08:00:00Z'
    })
    fireEvent.click(panel.getByRole('button', { name: '同时核对公开署名和日期' }))
    await panel.findByText(/公开署名标识有差异，发布日期一致/)
    expect(panel.queryByText(text)).toBeNull()
    expect(JSON.stringify(events)).not.toContain(text)
    expect(events.filter(e => e.action === 'article_byline_finish')).toEqual([
      expect.objectContaining({attempt: 'byline', path: articlePath, digest, author: 'd'.repeat(64)})
    ])
    fireEvent.click(panel.getByRole('button', { name: '仅预览当前正文' }))
  } else {
    expect(panel.queryByRole('button', { name: '与已登记样稿核对' })).toBeNull()
    expect(panel.queryByRole('button', { name: '同时核对公开署名和日期' })).toBeNull()
  }

  fireEvent.click(await panel.findByRole('button', { name: '确认公开并加入资料库' }))
  await panel.findByText(/已保存到当前主题的资料库/)
  expect(events.filter(event => event.text)).toEqual([expect.objectContaining({
    action: 'article_save', session: saved.session, preview: 'review-this', path: articlePath, text, search: 'one-search'
  })])
  expect(guest.loadURL).toHaveBeenCalledOnce()
  expect(executeBrowser).not.toHaveBeenCalled()
})

it('freezes a changed layout, confirms a new demonstration and stages a rollback without navigating', async () => {
  const origin = 'https://community.example'
  const page = { id: 'manual-new', name: '新社区', url: origin + '/' }
  const selected = { business_id: 'b', topic_id: 't' }

  const state = {
    ...catalog, current_business_id: 'b', run_epoch: 8, selection: selected,
    accounts: [{ ...catalog.accounts[0], manual_platforms: [page] }]
  }

  const rule = { path: '/search', parameter: 'q', layout: 'article' }
  const first = { origin, rule, passes: 2, version: 1, revision: 3, session: 'a'.repeat(64) }
  const suspended = { ...first, blocked: 'layout', revision: 4 }
  const second = { origin, rule: { ...rule, layout: 'list' }, passes: 0, version: 2, revision: 5, session: 'a'.repeat(64) }
  let current = first
  const events: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path === '/workspaces') { return state }

    if (path === '/workspaces/worker/poll') { return readyPoll }

    if (!path.startsWith('/workspaces/search-lesson')) { return { command: null } }
    const body = options!.body!
    events.push(body)

    switch (body.action) {
      case 'begin': return { ...current, attempt: 'own-lease', guard_version: 1 }

      case 'gate': return { ...current, attempt: 'own-lease', phase: body.phase, expires: Date.now() / 1000 + 5 }

      case 'drift': current = suspended;

 break

      case 'replace': current = second;

 break

      case 'history': return { ...current, history: [{ ...suspended, quality: {
        search: { started: 2, success: 1, empty: 0, failed: 1, paused: 0, takeover: 0, blocked: 0, unknown: 0, running: 0 }
      } }] }

      case 'restore': return { ...first, version: 3, revision: 6, passes: 0, restored_from: 1 }
    }

    return current
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await waitFor(() => expect(Object.values($workspaces.get())[0]?.selected).toEqual(selected))
  act(() => { $loginRequest.set({ owner: workerOwner, platform: page.id, url: page.url, openOnly: true, id: 'community' }) })
  const frame = await screen.findByRole('region', { name: '新社区页面' })
  await waitFor(() => expect(frame.querySelector('webview')).toBeTruthy())
  const guest = frame.querySelector('webview') as Guest
  const panel = within(frame)
  let url = page.url
  guest.getURL = () => url
  guest.loadURL = vi.fn(async next => { url = next })
  guest.executeJavaScript = vi.fn().mockResolvedValueOnce({ safe: true }).mockResolvedValueOnce({ safe: true })
    .mockResolvedValue({ layout: 'list', ids: ['post_5'] })
  fireEvent(guest, new Event('dom-ready'))
  fireEvent.click(await panel.findByRole('button', { name: '学习搜索' }, { timeout: 5000 }))
  fireEvent.change(await panel.findByLabelText('搜索关键词'), { target: { value: 'coffee' } })
  fireEvent.click(panel.getByRole('button', { name: '仅搜索一次' }))
  await panel.findByText(/已暂停 · 结果布局变化/)
  expect(events.find(e => e.action === 'drift')).toMatchObject({ reason: 'layout', attempt: 'own-lease', revision: 3 })
  expect(events.some(e => ['finish', 'cancel'].includes(String(e.action)))).toBe(false)
  expect(panel.queryByLabelText('搜索关键词')).toBeNull()
  fireEvent.click(panel.getByRole('button', { name: '重新识别当前页' }))
  const confirm = await panel.findByRole('button', { name: '保存为新版本并重新验证' })
  expect(panel.getByText(/原步骤.*文章卡片/)).toBeTruthy()
  expect(panel.getByText('本次变化 · 结果布局')).toBeTruthy()
  expect(panel.getByText(/核对列表中的公开链接/)).toBeTruthy()
  expect(events.some(e => e.action === 'replace')).toBe(false)
  fireEvent.click(confirm)
  fireEvent.click(await panel.findByRole('button', { name: '历史版本' }))
  expect(events.find(e => e.action === 'replace')).toMatchObject({ rule: second.rule, revision: 4 })
  expect(await panel.findByText('单次搜索 · 成功 1/2 次（50%）')).toBeTruthy()
  fireEvent.click(await panel.findByRole('button', { name: '回退到版本 1 并重新验证' }))
  await panel.findByText(/版本 3 · 试跑已通过 0\/2 次/)
  expect(panel.queryByText('单次搜索 · 成功 1/2 次（50%）')).toBeNull()
  expect(events.find(e => e.action === 'restore')).toMatchObject({ version: 1, revision: 5 })
  expect(panel.queryByRole('button', { name: '仅搜索一次' })).toBeNull()
  expect(guest.loadURL).toHaveBeenCalledTimes(1)
})

function discoveryFixture(mode: string, origin: string) {
  const entries = [{ path: '/search', parameter: 'q' }, { path: '/find', parameter: 'keyword' }]
  const grouped = ['category', 'cancel-lost', 'cancel-reload', 'cancel-switch', 'stale-save'].includes(mode)
  const rule = { ...entries[1], layout: grouped ? 'notes-article' : 'article' }
  const repair = mode.startsWith('repair')
  const base = { origin, rule: null, passes: 0, revision: 0, session: 'a'.repeat(64) }

  const initial = repair ? { ...base, rule: { ...entries[0], layout: 'list' }, blocked: 'layout', version: 1,
    revision: 4, passes: 2 } : base

  const grant = repair ? { ...initial, repair_version: 1 } : initial

  return { entries, grouped, rule, repair, base, initial, grant }
}

it.each(['confirm', 'reload', 'pause', 'category', 'cancel-lost', 'cancel-reload', 'cancel-switch', 'stale-save', 'repair', 'repair-changed'])('requires a choice and fresh permission before exploring a manual website (%s)', async mode => {
  const origin = 'https://books.example'
  const page = { id: 'manual-explore', name: '站内检索', url: origin + '/' }
  const selected = { business_id: 'b', topic_id: 't' }

  const state = { ...catalog, current_business_id: 'b', run_epoch: 8, selection: selected,
    accounts: [{ ...catalog.accounts[0], manual_platforms: [page] }] }

  const { entries, grouped, rule, repair, base, initial, grant } = discoveryFixture(mode, origin)
  let permit!: () => void
  const actions: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path === '/workspaces') { return state }

    if (path === '/workspaces/worker/poll') { return readyPoll }

    if (!path.startsWith('/workspaces/search-lesson')) { return { command: null } }
    const body = options!.body!
    actions.push(body)

    switch (body.action) {
      case 'probe':
        await new Promise<void>(resolve => { permit = resolve })

        return { ...grant, entry: entries[1], attempt: 'discovery', guard_version: 1 }

      case 'gate': return { ...grant, attempt: 'discovery', phase: body.phase, expires: Date.now() / 1000 + 5 }

      case 'suggest': return { ...initial, suggestion: { rule, count: 1 } }

      case 'cancel':
        if (mode === 'cancel-lost') { throw new Error('未收到取消回执') }

        if (mode === 'cancel-reload') { fireEvent(guest, new Event('did-start-navigation')) }

        return { origin, revision: 0, rule: null, passes: 0 }

      case 'status':
        return mode === 'cancel-switch' && actions.some(item => item.action === 'cancel')
          ? { ...initial, session: 'b'.repeat(64) } : initial

      case 'save': return { ...initial, revision: 1, version: 1, rule }

      case 'replace': return { ...base, revision: 5, version: 2, rule }

      default: return initial
    }
  })

  render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await waitFor(() => expect(Object.values($workspaces.get())[0]?.selected).toEqual(selected))
  act(() => { $loginRequest.set({ owner: workerOwner, platform: page.id, url: page.url, openOnly: true, id: 'explore' }) })
  const frame = await screen.findByRole('region', { name: '站内检索页面' })
  await waitFor(() => expect(frame.querySelector('webview')).toBeTruthy())
  const guest = frame.querySelector('webview') as Guest
  const panel = within(frame)
  let url = page.url
  guest.getURL = () => url
  guest.loadURL = vi.fn(async next => { url = next })
  guest.executeJavaScript = vi.fn().mockResolvedValueOnce(entries).mockResolvedValueOnce(entries).mockResolvedValueOnce(entries)
    .mockResolvedValueOnce(grouped ? { choices: ['notes-article', 'posts-list'] } : { layout: 'article', ids: ['post_test'] })
    .mockResolvedValueOnce(!grouped ? { layout: mode === 'repair-changed' ? 'list' : 'article', ids: ['post_test'] }
      : { layout: 'notes-article', ids: ['post_test'] })
    .mockResolvedValueOnce(mode === 'stale-save' ? { changed: true } : { layout: 'notes-article', ids: ['post_test'] })
  fireEvent(guest, new Event('dom-ready'))
  fireEvent.click(await panel.findByRole('button', { name: '学习搜索' }, { timeout: 5000 }))
  fireEvent.click(await panel.findByRole('button', { name: '查找搜索入口' }))
  const second = await panel.findByRole('button', { name: '/find · 参数 keyword' })
  expect(panel.queryByLabelText('探索关键词')).toBeNull()
  expect(actions.map(item => item.action)).toEqual(['status', 'status'])
  fireEvent.click(second)
  fireEvent.change(panel.getByLabelText('探索关键词'), { target: { value: '427851' } })
  expect(panel.getByText(/请换用公开词语/)).toBeTruthy()
  expect(panel.queryByText(/427851/)).toBeNull()
  fireEvent.click(panel.getByRole('button', { name: '允许本次探索' }))
  expect(actions.map(item => item.action)).toEqual(['status', 'status'])
  expect(guest.loadURL).not.toHaveBeenCalled()
  fireEvent.change(panel.getByLabelText('探索关键词'), { target: { value: 'books' } })
  expect(panel.getByText(origin + '/find?keyword=books')).toBeTruthy()
  fireEvent.click(panel.getByRole('button', { name: '允许本次探索' }))
  expect(guest.loadURL).not.toHaveBeenCalled()
  expect(actions.at(-1)).toMatchObject({ action: 'probe', entry: entries[1], revision: initial.revision, keyword: 'books' })

  if (repair) { expect(actions.at(-1)?.repair_version).toBe(1) }

  if (mode === 'reload') { fireEvent(guest, new Event('did-start-navigation')) }

  if (mode === 'pause') { fireEvent.click(panel.getByRole('button', { name: '丢弃示范' })) }
  await act(async () => permit())

  if (mode === 'reload' || mode === 'pause') {
    expect(guest.loadURL).not.toHaveBeenCalled()
    expect(actions.at(-1)).toMatchObject({ action: 'cancel', attempt: 'discovery' })
    expect(panel.queryByRole('button', { name: '确认步骤' })).toBeNull()

    return
  }

  if (grouped) {
    expect(actions.filter(item => item.action === 'cancel')).toMatchObject([{ attempt: 'discovery' }])

    if (mode === 'cancel-lost' || mode === 'cancel-reload') {
      await panel.findByText(mode === 'cancel-lost' ? /未收到取消回执/ : /结果页已切换/)
      expect(panel.queryByRole('group', { name: '选择结果分类' })).toBeNull()

      return
    }

    expect(actions.at(-1)?.action).toBe('status')

    if (mode === 'cancel-switch') {
      await panel.findByText(/规则或学习窗口已变化/)
      expect(panel.queryByRole('group', { name: '选择结果分类' })).toBeNull()

      return
    }

    fireEvent.click(await panel.findByRole('button', { name: '「笔记」中的文章卡片' }))
  }

  const approve = await panel.findByRole('button', { name: repair ? '保存为新版本并重新验证' : '确认步骤' })
  expect(guest.loadURL).toHaveBeenCalledExactlyOnceWith(origin + '/find?keyword=books')

  if (!grouped) { expect(actions.at(-1)).toMatchObject({ action: 'suggest', rule, count: 1 }) }
  expect(JSON.stringify(actions)).not.toContain('post_test')
  expect(panel.queryByLabelText('搜索关键词')).toBeNull()

  if (repair) {
    expect(panel.getByText(/原步骤.*\/search/)).toBeTruthy()
    expect(panel.getByText('本次变化 · 入口路径、关键词参数、结果布局')).toBeTruthy()
    expect(actions.some(item => item.action === 'replace')).toBe(false)
    fireEvent.click(approve)

    if (mode === 'repair-changed') {
      await waitFor(() => expect(panel.queryByRole('button', { name: '保存为新版本并重新验证' })).toBeNull())
      expect(actions.some(item => item.action === 'replace')).toBe(false)
      expect(panel.queryByLabelText('搜索关键词')).toBeNull()
    } else {
      await panel.findByText(/版本 2 · 试跑已通过 0\/2 次/)
      expect(actions.at(-1)).toMatchObject({ action: 'replace', revision: 4, rule })
    }

    return
  }

  fireEvent.click(approve)

  if (mode === 'stale-save') {
    await panel.findByText(/结果布局变化/)
    expect(actions.some(item => item.action === 'save')).toBe(false)
    expect(panel.queryByRole('button', { name: '确认步骤' })).toBeNull()

    return
  }

  await panel.findByText(/版本 1 · 试跑已通过 0\/2 次/)
  expect(actions.at(-1)).toMatchObject({ action: 'save', rule })
})

it.each(['failed', 'paused', 'blocked', 'unknown'])('records a %s search stop without reporting the page or keyword', async reason => {
  const page = { id: 'manual-stop', name: '检索', url: 'https://books.example/' }
  const selected = { business_id: 'b', topic_id: 't' }

  const state = {
    ...catalog, current_business_id: 'b', run_epoch: 8,
    businesses: [{ ...catalog.businesses[0], category: '', paused: 0 }],
    accounts: [{ ...catalog.accounts[0], conflict: '', held: 0, manual_platforms: [page] }]
  }

  $workspaces.set({ [ownerKey(workerOwner)]: { selected, catalog: state } })
  const rule = { path: '/search', parameter: 'q', layout: 'list' }
  const cancels: Record<string, unknown>[] = []

  const rest = vi.fn(async (_path: string, options: { body: Record<string, unknown> }) => {
    const { action } = options.body

    if (action === 'cancel') { cancels.push(options.body) }

    if (action === 'finish') { throw new Error('回执超时') }

    return { rule, origin: 'https://books.example', revision: 7, passes: 2, track_stop: true, attempt: 'one',
      guard_version: 1, session: 'a'.repeat(64), phase: options.body.phase, expires: Date.now() / 1000 + 5 }
  })

  const { container } = render(<div />)
  const guest = container.ownerDocument.createElement('webview') as Guest
  let url = page.url
  guest.getURL = () => url
  guest.executeJavaScript = vi.fn().mockResolvedValueOnce(reason === 'blocked' ? null : { safe: true })
    .mockResolvedValueOnce({ safe: true })
    .mockResolvedValue({ layout: 'list', ids: ['post_private'] })
  guest.loadURL = vi.fn(async next => {
    if (reason === 'failed') { throw new Error('private network error') }

    if (reason === 'paused') { await new Promise<void>(resolve => { guest.stop = resolve }) }
    url = next
  })
  container.append(guest)

  try {
    render(<SearchLesson ctx={{ rest } as unknown as PluginContext} guest={guest} owner={workerOwner} page={page} worker="worker" />)
    fireEvent.click(screen.getByRole('button', { name: '学习搜索' }))
    fireEvent.change(await screen.findByLabelText('搜索关键词'), { target: { value: 'private' } })
    fireEvent.click(screen.getByRole('button', { name: '仅搜索一次' }))

    if (reason === 'paused') {
      await waitFor(() => expect(guest.loadURL).toHaveBeenCalledOnce())
      fireEvent.click(screen.getByRole('button', { name: '暂停并收起' }))
    }

    await waitFor(() => expect(cancels).toHaveLength(1))
    expect(cancels[0]).toMatchObject({ reason, revision: 7, attempt: 'one' })
    expect(JSON.stringify(cancels)).not.toContain('private')
  } finally { guest.remove() }
})

it('收到旧版跨站回执时继续执行同一轮领取的任务，分发提醒打开原主题', async () => {
  vi.useFakeTimers()
  const scope = { business_id: 'b', topic_id: 't' }
  let deliver = false
  vi.mocked(executeBrowser).mockResolvedValueOnce({ state: 'confirmed' })

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path === '/workspaces/worker/poll' && deliver) {
      deliver = false

      return {
        operator_notices: [{ id: 'reminder', message: '读者社区 · 已核实发布', scope, destination: 'distribution' }],
        publication_notices: [
          { id: 'old', scope, content_id: 'sample', site: 'reader', state: 'published' },
          { id: 'review', scope, action_id: 'abc12345', platform: 'published' }
        ],
        command: { id: 'next', kind: 'account', scope, payload: {}, expires: Date.now() / 1000 + 120 }
      }
    }

    return { command: null }
  })

  const { container } = render(<OperationsWorker ctx={{ rest } as unknown as PluginContext} />)
  await showReadyWorker()
  Object.assign(container.querySelector('webview')!, { getURL: () => 'https://www.xiaohongshu.com/explore' })
  deliver = true
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(executeBrowser).toHaveBeenCalledTimes(1)
  expect(rest).toHaveBeenCalledWith(expect.stringContaining('/worker/ack?'), expect.objectContaining({
    body: expect.objectContaining({ id: 'next' })
  }))
  expect(host.notify).toHaveBeenCalledTimes(2)
  const [notice, review] = vi.mocked(host.notify).mock.calls
  notice[0].action!.onClick()
  expect(host.navigate).toHaveBeenCalledWith('/content?tab=distribution&business_id=b&topic_id=t')
  review[0].action!.onClick()
  expect(host.navigate).toHaveBeenCalledWith('/content?tab=published&record=abc12345&business_id=b&topic_id=t')
})
