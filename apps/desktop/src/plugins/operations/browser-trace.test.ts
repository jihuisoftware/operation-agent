import { afterEach, expect, it, vi } from 'vitest'

import { createBrowserTrace } from './browser-trace'
import type { Api, BrowserCommand, Guest } from './types'

it('reports only the login state from a private task account check', async () => {
  const api = vi.fn().mockResolvedValue({})
  const command: BrowserCommand = { id: 'dm', kind: 'inbox', payload: { kind: 'dm' }, expires: Date.now() / 1000 + 60 }
  const trace = createBrowserTrace(command, {} as Guest, api, 'worker')
  await trace.step('account', async () => ({ state: 'logged_in', account_id: 'private', body: 'private' }))
  expect(api.mock.calls[1][1].result).toEqual({ state: 'logged_in' })
  expect(JSON.stringify(api.mock.calls)).not.toContain('private')
})

it('omits page captures, URLs and script details from failed counter observations', async () => {
  const api = vi.fn().mockResolvedValue({})
  const command: BrowserCommand = { id: 'read', kind: 'account', payload: { readonly_inventory: 'xiaohongshu_metrics' }, expires: Date.now() / 1000 + 60 }
  const guest = { getURL: () => 'https://example.org/?private', executeJavaScript: vi.fn(), capturePage: vi.fn() } as unknown as Guest
  const trace = createBrowserTrace(command, guest, api, 'worker')
  await expect(trace.step('execution', async () => { throw new Error('private') })).rejects.toThrow()
  expect(guest.capturePage).not.toHaveBeenCalled()
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  expect(JSON.stringify(api.mock.calls)).not.toContain('private')
})

it('does not start an external action when its durable start cannot be saved', async () => {
  const operation = vi.fn(async () => ({ state: 'submitted' }))
  const api = vi.fn(async () => { throw new Error('台账不可用') })
  const trace = createBrowserTrace({ id: 'command' } as BrowserCommand, { getURL: () => 'https://www.xiaohongshu.com' } as Guest, api as Api, 'worker')
  await expect(trace.step('submit', operation)).rejects.toThrow('台账不可用')
  expect(operation).not.toHaveBeenCalled()
})

it('retains a failed completion record without retrying the submitted operation', async () => {
  const operation = vi.fn(async () => ({ state: 'submitted' }))
  const api = vi.fn().mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('写入中断')).mockResolvedValue({})
  const guest = { getURL: () => 'https://www.xiaohongshu.com', executeJavaScript: async () => ({ title: '页面' }) } as unknown as Guest
  const trace = createBrowserTrace({ id: 'command' } as BrowserCommand, guest, api as Api, 'worker')
  await expect(trace.step('submit', operation)).rejects.toThrow('写入中断')
  expect(operation).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenLastCalledWith('/worker/steps', expect.objectContaining({ phase: 'failed', error: expect.stringContaining('写入中断') }))
})


afterEach(() => vi.useRealTimers())

it('finishes its failure record even when page diagnostics never return', async () => {
  vi.useFakeTimers()
  const api = vi.fn(async () => ({}))
  const guest = { getURL: () => 'https://www.xiaohongshu.com', executeJavaScript: () => new Promise(() => {}), capturePage: () => new Promise(() => {}) } as unknown as Guest
  const trace = createBrowserTrace({ id: 'command', expires: Date.now() / 1000 + 120 } as BrowserCommand, guest, api as Api, 'worker')
  const pending = trace.step('inventory', async () => { throw new Error('页面失败') })
  const rejected = expect(pending).rejects.toThrow('页面失败')
  await vi.advanceTimersByTimeAsync(3001)
  await rejected
  expect(api).toHaveBeenLastCalledWith('/worker/steps', expect.objectContaining({ phase: 'failed', page_error: expect.stringContaining('取证超时') }))
})
