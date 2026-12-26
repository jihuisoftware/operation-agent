import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentReview } from './content-review'

afterEach(cleanup)

const row = {
  id: 'draft',
  title: '路线安排',
  body: '九点开放',
  asset_ids: [],
  content_revision: 'old',
  policy_version: 4,
  source_refresh: true,
  material_problem: '来源依据已变化'
}

const reply = {
  issued: Math.floor(Date.now() / 1000),
  request_id: 'token',
  review: 'stamp',
  changes: ['北门', '南门'].map((title, i) => ({
    id: 'item' + i,
    title,
    previous_title: title,
    previous: '九点开放',
    current: '十点开放',
    was_incomplete: true
  }))
}

const open = () => fireEvent.click(screen.getByRole('button', { name: '核对补全的来源' }))

it('requires a separate choice for each repaired citation and sends only the review receipt', async () => {
  const rest = vi
    .fn()
    .mockResolvedValueOnce(reply)
    .mockResolvedValueOnce({ id: 'draft', state: 'pending_review', changed: 2 })

  const refresh = vi.fn().mockResolvedValue(undefined)
  render(<ContentReview ctx={{ rest } as unknown as PluginContext} refresh={refresh} row={row} />)
  expect(rest).not.toHaveBeenCalled()
  open()
  const dialog = within(await screen.findByRole('dialog'))
  expect(dialog.getByText('北门')).toBeTruthy()
  expect(dialog.getByLabelText('补全后的正文').textContent).toBe('十点开放')
  const confirm = dialog.getByRole('button', { name: '更新引用并退回待审核' })
  expect(confirm).toHaveProperty('disabled', true)
  fireEvent.click(dialog.getByRole('checkbox'))
  expect(confirm).toHaveProperty('disabled', true)
  fireEvent.click(dialog.getByText('下一条'))
  expect(dialog.getByText('南门')).toBeTruthy()
  expect(dialog.getByRole('checkbox').getAttribute('aria-checked')).toBe('false')
  fireEvent.click(dialog.getByRole('checkbox'))
  fireEvent.click(confirm)
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce())
  expect(rest).toHaveBeenCalledTimes(2)
  expect(rest.mock.calls[1][0]).toBe('/content/draft/source-refresh')
  expect(rest.mock.calls[1][1].body).toEqual({
    action: 'apply',
    content_revision: 'old',
    version: 4,
    expected_release_revision: 0,
    request_id: 'token',
    issued: reply.issued,
    review: 'stamp',
    confirmed: ['item0', 'item1']
  })
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('preserves a late change to long Unicode text and discards stale confirmation on failure', async () => {
  const prefix = '🌿'.repeat(200)
  const change = { ...reply.changes[0], previous: prefix + '九点', current: prefix + '十点' }

  const rest = vi
    .fn()
    .mockResolvedValueOnce({ ...reply, changes: [change] })
    .mockRejectedValueOnce(new Error('配图已撤回'))

  const refresh = vi.fn()
  render(<ContentReview ctx={{ rest } as unknown as PluginContext} refresh={refresh} row={row} />)
  open()
  const dialog = within(await screen.findByRole('dialog'))
  expect(dialog.getByLabelText('补全后的正文').textContent).toBe('…' + '🌿'.repeat(100) + '十点')
  fireEvent.click(dialog.getByText('展开完整正文'))
  expect(dialog.getByLabelText('引用时的正文').textContent).toBe(change.previous)
  fireEvent.click(dialog.getByRole('checkbox'))
  fireEvent.click(dialog.getByText('更新引用并退回待审核'))
  await screen.findByText('配图已撤回')
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(refresh).not.toHaveBeenCalled()
})

it('drops a late comparison when the manuscript changes and never applies a cancelled review', async () => {
  let release!: (value: unknown) => void

  const rest = vi
    .fn()
    .mockReturnValueOnce(
      new Promise(resolve => {
        release = resolve
      })
    )
    .mockResolvedValue(reply)

  const ctx = { rest } as unknown as PluginContext
  const refresh = vi.fn()
  const view = render(<ContentReview ctx={ctx} refresh={refresh} row={row} />)
  open()
  view.rerender(<ContentReview ctx={ctx} refresh={refresh} row={{ ...row, content_revision: 'new' }} />)
  release(reply)
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(screen.queryByRole('dialog')).toBeNull()
  open()
  const dialog = within(await screen.findByRole('dialog'))
  fireEvent.click(dialog.getByRole('checkbox'))
  fireEvent.click(dialog.getByRole('button', { name: '取消' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(rest.mock.calls.every(([, options]) => options.body.action === 'preview')).toBe(true)
  expect(refresh).not.toHaveBeenCalled()
})
