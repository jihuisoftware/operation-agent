import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ObservationList, PhoneObservations } from './phone-observations'

afterEach(cleanup)
const props = { platform: '', source: '', openMessage: vi.fn(), refresh: vi.fn(), revision: 0 }
const entry = { id: 'mark', post: 'post123', comment: '', source: 'abcd1234', state: 'manual', received: '2026-12-19T00:00:00Z' }

it('loads mobile leads on demand, offers only matched messages and withdraws the specific reference', async () => {
  const rest = vi.fn(async (_path: string, _options?: unknown) => ({
    items: [entry, { ...entry, id: 'two', comment: 'abc', state: 'linked', message: 'original' }],
    next: null
  }))

  render(<PhoneObservations {...props} ctx={{ rest } as unknown as PluginContext} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  await screen.findByText(/缺少评论编号/)
  expect(screen.getAllByText('查看原消息')).toHaveLength(1)
  fireEvent.click(screen.getByText('查看原消息'))
  expect(props.openMessage).toHaveBeenCalledWith('original')
  fireEvent.click(screen.getAllByText('撤回线索')[0])
  await waitFor(() => expect(props.refresh).toHaveBeenCalled())
  expect(rest).toHaveBeenLastCalledWith('/messages/phone-observations', { method: 'POST', body: { action: 'withdraw', id: 'mark' } })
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
