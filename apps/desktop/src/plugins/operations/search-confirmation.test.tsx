import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { SearchLesson } from './search-lesson'
import type { Guest } from './types'
import { $workspaces, ownerKey } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async original => {
  const sdk = await original<Record<string, unknown>>()
  const { atom } = await import('nanostores')
  const { useStore } = await import('@nanostores/react')

  return {
    ...sdk, useValue: useStore,
    host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'teaching' }), gateway: atom('open') } }
  }
})

afterEach(() => {
  cleanup()
  $workspaces.set({})
})

const origin = 'https://books.example'
const owner = { connectionId: 'local', profile: 'teaching', account_id: 'a', business_id: 'b', topic_id: 't' }
const page = { id: 'manual-library', name: '书站', url: origin + '/' }

async function panel(grouped = false) {
  $workspaces.set({ [ownerKey(owner)]: {
    selected: { business_id: 'b', topic_id: 't' },
    catalog: { businesses: [], run_epoch: 2, current_business_id: 'b',
      topics: [{ id: 't', business_id: 'b', name: '读书', archived: 0 }],
      accounts: [{ id: 'a', identity: '', held: 0, conflict: '', manual_platforms: [page] }] }
  } })
  const state = { origin, rule: null, revision: 0, passes: 0, session: 'a'.repeat(64) }
  const requests: Record<string, unknown>[] = []

  const rest = vi.fn(async (_path: string, opts: { body: Record<string, unknown> }) => {
    requests.push(opts.body)

    return opts.body.action === 'save' ? { ...state, rule: opts.body.rule, revision: 1, version: 1 } : state
  })

  const url = origin + '/search?q=PrivateDemo'
  const snapshot = { layout: grouped ? 'posts-list' : 'list', ids: ['post_first', 'post_second'] }
  const execute = vi.fn(async (): Promise<unknown> => snapshot)

  if (grouped) {execute.mockResolvedValueOnce({ choices: ['articles-article', 'posts-list'] })}

  const guest = Object.assign(new EventTarget(), { executeJavaScript: execute,
    getURL: vi.fn(() => url), loadURL: vi.fn(), isConnected: true })

  render(<SearchLesson ctx={{ rest } as unknown as PluginContext} guest={guest as unknown as Guest}
    owner={owner} page={page} worker="foreground" />)
  fireEvent.click(screen.getByRole('button', { name: '学习搜索' }))
  const inspect = await screen.findByRole('button', { name: '识别当前结果页' })

  const identify = async () => {
    fireEvent.click(inspect)

    if (grouped) {fireEvent.click(await screen.findByRole('button', { name: '「帖子」中的列表' }))}

    return screen.findByRole('button', { name: '确认步骤' })
  }

  return { identify, snapshot, requests, guest, execute, rest, state }
}

it('rechecks even a plain results page and keeps the demonstration evidence out of requests', async () => {
  const { identify, requests, guest, execute } = await panel()
  fireEvent.click(await identify())
  await screen.findByText(/版本 1 · 试跑已通过 0\/2 次/)
  expect(execute).toHaveBeenCalledTimes(2)
  expect(guest.loadURL).not.toHaveBeenCalled()
  expect(requests.filter(r => r.action === 'save')).toEqual([expect.objectContaining({
    rule: { path: '/search', parameter: 'q', layout: 'list' }
  })])
  expect(JSON.stringify(requests)).not.toMatch(/PrivateDemo|post_first|post_second/)
})

it.each(['replace', 'reorder', 'category', 'same-url', 'keyword', 'unsafe'])('discards a stale %s candidate without saving', async change => {
  const { identify, snapshot, requests, guest, execute } = await panel(change === 'category')
  const approve = await identify()

  if (change === 'same-url') {
    act(() => guest.dispatchEvent(new Event('did-start-navigation')))
  } else {
    if (change === 'keyword') {guest.getURL.mockReturnValue(origin + '/search?q=Another')}

    if (change === 'unsafe') {execute.mockResolvedValueOnce(null)}

    if (change === 'reorder') {execute.mockResolvedValueOnce({ ...snapshot, ids: [...snapshot.ids].reverse() })}

    if (change === 'replace' || change === 'category') {
      execute.mockResolvedValueOnce({ ...snapshot, ids: ['post_changed', 'post_second'] })
    }

    fireEvent.click(approve)
  }

  await waitFor(() => expect(screen.queryByRole('button', { name: '确认步骤' })).toBeNull())
  expect(requests.some(row => row.action === 'save' || row.action === 'replace')).toBe(false)
  expect(screen.getByRole('button', { name: '识别当前结果页' })).toBeTruthy()
  expect(guest.loadURL).not.toHaveBeenCalled()

  if (change === 'keyword') {expect(execute).toHaveBeenCalledTimes(1)}
})

it('does not show a late candidate after a same-address reload during identification', async () => {
  const { execute, guest, snapshot, requests } = await panel()
  execute.mockImplementationOnce(async () => {
    guest.dispatchEvent(new Event('did-navigate-in-page'))

    return snapshot
  })
  fireEvent.click(screen.getByRole('button', { name: '识别当前结果页' }))
  await screen.findByRole('alert')
  expect(execute).toHaveBeenCalledOnce()
  expect(screen.queryByRole('button', { name: '确认步骤' })).toBeNull()
  expect(requests.some(row => row.action === 'save')).toBe(false)
})

it('does not offer a late category after the results page reloads', async () => {
  const { guest, execute } = await panel()
  execute.mockImplementationOnce(async () => {
    guest.dispatchEvent(new Event('did-start-navigation'))

    return { choices: ['posts-list', 'articles-article'] }
  })
  fireEvent.click(screen.getByRole('button', { name: '识别当前结果页' }))
  await screen.findByRole('alert')
  expect(screen.queryByRole('group', { name: '选择结果分类' })).toBeNull()
})

it('never inspects the replacement document while waiting for permission', async () => {
  const { guest, execute, rest, state } = await panel()
  rest.mockImplementationOnce(async () => {
    guest.dispatchEvent(new Event('did-start-navigation'))

    return state
  })
  fireEvent.click(screen.getByRole('button', { name: '识别当前结果页' }))
  await screen.findByRole('alert')
  expect(execute).not.toHaveBeenCalled()
})

it('drops the old sample and requires reopening after the lesson session changes', async () => {
  const { identify, execute, rest, state, requests } = await panel()
  const confirm = await identify()
  rest.mockResolvedValueOnce({ ...state, session: 'different' })
  fireEvent.click(confirm)
  await screen.findByRole('alert')
  expect(screen.queryByRole('button', { name: '确认步骤' })).toBeNull()
  expect(screen.getByRole('button', { name: '学习搜索' })).toBeTruthy()
  expect(execute).toHaveBeenCalledTimes(1)
  expect(requests.some(row => row.action === 'save')).toBe(false)
})

it('does not read the chosen category under a different search term', async () => {
  const { guest, execute } = await panel(true)
  fireEvent.click(screen.getByRole('button', { name: '识别当前结果页' }))
  const choose = await screen.findByRole('button', { name: '「帖子」中的列表' })
  guest.getURL.mockReturnValue(origin + '/search?q=Different')
  fireEvent.click(choose)
  await screen.findByRole('alert')
  expect(execute).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: '确认步骤' })).toBeNull()
})

it.each(['confirmed', 'lost', 'wrong-session'] as const)('only shows a confirmed layout freeze after a %s response', async mode => {
  const { identify, execute, guest, rest, state } = await panel()
  fireEvent.click(await identify())
  const input = await screen.findByLabelText('搜索关键词')
  const rule = { path: '/search', parameter: 'q', layout: 'list' }
  const active = { ...state, revision: 1, version: 1, rule }
  const permit = { ...active, attempt: 'once', guard_version: 1 }
  const events: unknown[] = []

  rest.mockImplementation(async (_path, { body }) => {
    events.push(body.action)

    if (body.action === 'gate') {return { ...permit, phase: body.phase, expires: Date.now() / 1000 + 5 }}

    if (body.action === 'drift') {
      if (mode === 'lost') {throw new Error('回执丢失')}

      return { ...active, revision: 2, blocked: 'layout', session: mode === 'confirmed' ? state.session : 'old' }
    }

    return permit
  })
  guest.loadURL.mockImplementation((next: string) => { guest.getURL.mockReturnValue(next) })
  execute.mockResolvedValueOnce({ safe: true }).mockResolvedValueOnce({ safe: true })
    .mockResolvedValueOnce({ layout: 'article', ids: ['post_other'] })
  fireEvent.change(input, { target: { value: 'tea' } })
  fireEvent.click(screen.getByRole('button', { name: '允许本次试跑' }))

  if (mode === 'confirmed') {
    await screen.findByText(/已暂停 · 结果布局变化/)
    expect(events).not.toContain('cancel')
  } else {
    await screen.findByRole('alert')
    expect(screen.queryByText(/已暂停 · 结果布局变化/)).toBeNull()
    expect(screen.getByRole('button', { name: '学习搜索' })).toBeTruthy()
    expect(events).toContain('cancel')
  }

  expect(events.filter(action => action === 'drift')).toHaveLength(1)
  expect(events).not.toContain('finish')
})
