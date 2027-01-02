import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { SiteReply } from './site-reply'

afterEach(cleanup)

const checked = '/messages/comment/approval-status?receipt=selector'

const offer = { state: 'reviewed' as const, text: '周六开放。', review: 'review-token', can_send: true,
  approval_receipt: 'selector' }

async function approve(rest: ReturnType<typeof vi.fn>) {
  const refresh = vi.fn()
  const ctx = { rest } as unknown as PluginContext

  const view = render(<SiteReply busy={false} comment="周末开放吗？" ctx={ctx} destination="抖音 · 原账号"
    id="comment" manual offer={offer} refresh={refresh} revision="2:" site="douyin" />)

  fireEvent.click(screen.getByRole('button', { name: '批准网页回复' }))
  fireEvent.click(await screen.findByRole('checkbox', { name: /确认尚未回复/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认发送一次' }))

  return { refresh, view }
}

it('recovers a lost local response by reading just the original selector and then refreshing the message', async () => {
  const rest = vi.fn().mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ state: 'recorded' })
  const { refresh } = await approve(rest)

  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1))
  expect(rest.mock.calls).toEqual([
    ['/messages/comment', { method: 'POST',
      body: { operation: 'site_send', revision: '2:', review: 'review-token', confirmed: true } }],
    [checked]
  ])
  expect(screen.getByRole('status').textContent).toContain('已记录本次批准')
  expect(screen.queryByRole('button', { name: '批准网页回复' })).toBeNull()
  expect(screen.queryByText(/已在原评论核实本人回复/)).toBeNull()
})

it.each(['unconfirmed', 'conflict', 'offline'])('a %s receipt can only be read again', async state => {
  const rest = vi.fn().mockRejectedValueOnce(new Error('lost'))

  if (state === 'offline') {rest.mockRejectedValueOnce(new Error('offline'))}
  else {rest.mockResolvedValueOnce({ state })}

  rest.mockResolvedValueOnce({ state: 'recorded' })
  const { refresh } = await approve(rest)

  await screen.findByRole('alert')
  expect(refresh).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: '批准网页回复' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '只核对本次批准' }))
  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1))
  expect(rest.mock.calls.slice(1)).toEqual([[checked], [checked]])
})

it('never reopens the original send button while an acknowledged approval waits for its new detail', async () => {
  const rest = vi.fn().mockResolvedValueOnce({ ok: true })
  const { refresh } = await approve(rest)

  await screen.findByText(/已记录本次批准/)
  expect(rest).toHaveBeenCalledTimes(1)
  expect(refresh).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: '批准网页回复' })).toBeNull()
})

it('ignores a late receipt once the original comment has been closed', async () => {
  let finish!: (result: { state: string }) => void

  const rest = vi.fn().mockRejectedValueOnce(new Error('offline')).mockReturnValueOnce(
    new Promise(resolve => { finish = resolve })
  )

  const { refresh, view } = await approve(rest)

  await screen.findByText(/正在核对本次回复/)
  view.unmount()
  await act(async () => { finish({ state: 'recorded' }) })
  expect(refresh).not.toHaveBeenCalled()
  expect(rest).toHaveBeenCalledTimes(2)
})
