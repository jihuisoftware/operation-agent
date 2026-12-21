import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { PhoneObservations } from './phone-observations'

afterEach(cleanup)

const props = { platform: '', source: '', revision: 0, openMessage: vi.fn(), refresh: vi.fn() }

const lead = { id: 'lead', post: 'post123', comment: '', phone: 2, sequence: 8,
  received: '2026-12-19T00:00:00Z', state: 'manual', comparison: { review: 'initial' } }

const page = { items: [{ message: 'msg', comment: 'comment42', review: 'seen', text: '请问哪天开门？', received: lead.received }],
  next: null }

const endpoint = '/messages/phone-observations'

async function start(ctx: PluginContext) {
  const view = render(<PhoneObservations {...props} ctx={ctx} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  fireEvent.click(await screen.findByRole('button', { name: '对照同笔记评论 · 手机 2 · 线索 8' }))

  return view
}

it('compares only an explicitly selected comment and reverses the note without opening a reply', async () => {
  let saved = false

  const rest = vi.fn(async (_path: string, options?: { body: { action: string } }) => {
    if (!options) {
      return { items: [saved ? { ...lead, comparison: { review: 'undo', comment: 'comment42' } } : lead] }
    }

    if (options.body.action === 'compare_options') {return page}
    saved = options.body.action === 'remember_comparison'

    return { state: saved ? 'compared' : 'cleared' }
  })

  const ctx = { rest } as unknown as PluginContext
  const view = await start(ctx)
  await screen.findByText('请问哪天开门？')
  expect(rest).toHaveBeenLastCalledWith(endpoint, { method: 'POST', body: { action: 'compare_options', id: 'lead', review: 'initial' } })
  expect(screen.queryByText('查看原消息')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '选择评论 comment42' }))
  expect(screen.getByRole('dialog').textContent).toContain('手机 2 · 线索 8')
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(rest).toHaveBeenCalledTimes(2)
  fireEvent.click(screen.getByRole('button', { name: '选择评论 comment42' }))
  fireEvent.click(screen.getByRole('button', { name: '记录对照' }))
  await waitFor(() => expect(props.refresh).toHaveBeenCalledTimes(1))
  expect(rest).toHaveBeenLastCalledWith(endpoint, { method: 'POST', body: {
    action: 'remember_comparison', id: 'lead', review: 'seen', message: 'msg'
  } })
  view.rerender(<PhoneObservations {...props} ctx={ctx} revision={1} />)
  await screen.findByText(/已人工对照.*comment42/)
  expect(screen.queryByText('查看原消息')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '撤销对照 · 手机 2 · 线索 8' }))
  await waitFor(() => expect(props.refresh).toHaveBeenCalledTimes(2))
  expect(rest).toHaveBeenLastCalledWith(endpoint, { method: 'POST', body: {
    action: 'clear_comparison', id: 'lead', review: 'undo'
  } })
  expect(props.openMessage).not.toHaveBeenCalled()
})

it('discards late public comments on an owner change', async () => {
  let reply!: (value: typeof page) => void
  const pending = new Promise<typeof page>(resolve => {reply = resolve})
  const rest = vi.fn(async (_path: string, options?: unknown) => options ? pending : { items: [lead] })
  const view = await start({ rest } as unknown as PluginContext)
  const other = { rest: async () => ({ items: [] }) } as unknown as PluginContext

  view.rerender(<PhoneObservations {...props} ctx={other} />)
  await screen.findByText('当前页暂无手机线索。')
  await act(async () => reply(page))
  expect(screen.queryByText('请问哪天开门？')).toBeNull()
  expect(rest).toHaveBeenCalledTimes(2)
})

it('closes stale candidates and asks for a refresh when a comparison result is unknown', async () => {
  const rest = vi.fn(async (_path: string, options?: { body: { action: string } }) => {
    if (!options) {return { items: [lead] }}

    if (options.body.action === 'compare_options') {return page}
    throw new Error('lost response')
  })

  await start({ rest } as unknown as PluginContext)
  fireEvent.click(await screen.findByRole('button', { name: '选择评论 comment42' }))
  fireEvent.click(screen.getByRole('button', { name: '记录对照' }))
  expect((await screen.findByRole('alert')).textContent).toContain('刷新手机线索')
  expect(screen.queryByText('请问哪天开门？')).toBeNull()
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(rest).toHaveBeenCalledTimes(3)
})
