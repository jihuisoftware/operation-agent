import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ObservationList, PhoneObservations } from './phone-observations'

afterEach(cleanup)
const props = { platform: '', source: '', openMessage: vi.fn(), refresh: vi.fn(), revision: 0 }
const entry = { id: 'mark', post: 'post123', comment: '', source: 'abcd1234', state: 'manual', received: '2026-12-19T00:00:00Z' }

it('loads mobile leads on demand, offers only matched messages and withdraws the specific reference', async () => {
  const rest = vi.fn(async (_path: string, options?: unknown) => options ? { state: 'withdrawn' } : ({
    review: 'a'.repeat(64),
    items: [{ ...entry, phone: 1, sequence: 4 }, { ...entry, id: 'two', comment: 'abc', state: 'linked', message: 'original',
      phone: 2, sequence: 8 }],
    next: null
  }))

  render(<PhoneObservations {...props} ctx={{ rest } as unknown as PluginContext} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  await screen.findByText(/缺少评论编号/)
  expect(screen.getAllByText('查看原消息')).toHaveLength(1)
  fireEvent.click(screen.getByText('查看原消息'))
  expect(props.openMessage).toHaveBeenCalledWith('original')
  expect(screen.queryByText(/abcd1234/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '撤回线索 · 手机 2 · 线索 8' }))
  expect(screen.getByRole('dialog').textContent).toContain('评论 abc')
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '撤回线索 · 手机 1 · 线索 4' }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  await waitFor(() => expect(props.refresh).toHaveBeenCalled())
  expect(rest).toHaveBeenLastCalledWith('/messages/phone-observations', {
    method: 'POST', body: { action: 'withdraw', id: 'mark', review: 'a'.repeat(64) }
  })
})

it('discards an open withdrawal confirmation when switching owners', async () => {
  const rest = vi.fn(async () => ({ items: [entry], next: null }))
  const ctx = { rest } as unknown as PluginContext
  const view = render(<PhoneObservations {...props} ctx={ctx} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  fireEvent.click(await screen.findByRole('button', { name: /撤回线索/ }))
  expect(screen.getByRole('dialog')).toBeTruthy()
  const next = { rest: vi.fn(async () => ({ items: [], next: null })) } as unknown as PluginContext
  view.rerender(<PhoneObservations {...props} ctx={next} />)
  await screen.findByText(/暂无手机线索/)
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(rest).toHaveBeenCalledTimes(1)
})

it('closes a legacy record on a lost withdrawal response until an explicit refresh', async () => {
  const rest = vi.fn().mockResolvedValueOnce({ items: [entry], next: null }).mockResolvedValueOnce(null)
    .mockResolvedValueOnce({ items: [], next: null })

  const ctx = { rest } as unknown as PluginContext
  const refresh = vi.fn()
  const view = render(<PhoneObservations {...props} ctx={ctx} refresh={refresh} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  fireEvent.click(await screen.findByRole('button', { name: /撤回线索/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  await screen.findByText(/撤回结果尚未确认/)
  expect(rest.mock.calls[1][1].body).toEqual({ action: 'withdraw', id: entry.id })
  expect(screen.queryByRole('button', { name: /撤回线索/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '刷新手机线索' }))
  expect(refresh).toHaveBeenCalledOnce()
  view.rerender(<PhoneObservations {...props} ctx={ctx} refresh={refresh} revision={1} />)
  await screen.findByText(/暂无手机线索/)
  expect(rest.mock.calls.filter(([, request]) => request?.method === 'POST')).toHaveLength(1)
})

it('does not render a late response from the previous owner or show mobile leads on another platform', async () => {
  let finish!: () => void
  const before = { rest: vi.fn(() => new Promise(resolve => { finish = () => resolve({ items: [entry] }) })) } as unknown as PluginContext
  const next = { rest: vi.fn(async () => ({ items: [] })) } as unknown as PluginContext
  const view = render(<PhoneObservations {...props} ctx={before} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  await waitFor(() => expect(before.rest).toHaveBeenCalled())
  view.rerender(<PhoneObservations {...props} ctx={next} />)
  await screen.findByText(/暂无手机线索/)
  await act(async () => { finish() })
  expect(screen.queryByText(/post123/)).toBeNull()
  view.rerender(<PhoneObservations {...props} ctx={next} platform="zhihu" />)
  expect(screen.queryByText(/手机线索 · 小红书/)).toBeNull()
})

it('shows web and phone provenance without offering an additional reply', () => {
  render(<ObservationList items={[{ surface: 'web', received: entry.received },
    { surface: 'android', source: entry.source, received: entry.received }]} />)
  expect(screen.getByText(/网页通知/)).toBeTruthy()
  expect(screen.getByText(/手机分享 abcd1234/)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

it('keeps two same-prefix phones distinct on the original notification', () => {
  render(<ObservationList items={[{ surface: 'web', received: entry.received },
    { surface: 'android', source: entry.source, phone: 2, sequence: 8, received: entry.received },
    { surface: 'android', source: entry.source, phone: 3, sequence: 9, received: entry.received }]} />)
  expect(screen.queryByText(/abcd1234/)).toBeNull()
  expect(screen.getByText(/手机 2 · 线索 8/)).toBeTruthy()
  expect(screen.getByText(/手机 3 · 线索 9/)).toBeTruthy()
})
