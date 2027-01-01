import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentLibrary } from './content-library'
import { DecisionButton } from './creative-decision'

afterEach(cleanup)

const row = { id: 'article', title: '一张照片', created: '2027-01-01T01:00:00Z', asset_ids: [], excerpt: '喝水时的样子' }
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))

it('确认前不修改，暂不发后可以从待审核页恢复，整个过程不要求填写原因', async () => {
  let held = false
  const writes: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body: Record<string, unknown> }) => {
    if (path.startsWith('/library/content')) {
      return { compact: true, actions: [], content: held ? [] : [row], has_active: false,
        counts: { drafts: Number(!held), pending: 0, published: 0 }, declined_count: Number(held) }
    }

    if (path === '/content/article/details') {
      return { content: { ...row, body: '两只小爪子。', policy_version: 1, content_revision: 'old', source_ids: [] },
        decision_offer: { action: 'decline', revision: 'first' }, assets: [], sources: [] }
    }

    if (path === '/content/declined?page=1') {
      return { items: [{ ...row, at: row.created, decision_offer: { action: 'restore', revision: 'second' } }], more: false }
    }

    if (path === '/content/article/decision' && options?.body) {
      writes.push(options.body)
      held = options.body.action === 'decline'

      return { state: held ? 'declined' : 'pending_review' }
    }

    throw Error(path)
  })

  render(<MemoryRouter><ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="drafts" /></MemoryRouter>)
  await click('展开全文和图片')
  await click('这条不发')
  const prompt = await screen.findByRole('dialog')
  expect(within(prompt).queryByRole('textbox')).toBeNull()
  fireEvent.click(within(prompt).getByText('取消'))
  expect(writes).toEqual([])
  await click('这条不发')
  await click('确认不发')
  await click('暂不发 · 1')
  expect(await screen.findByText(row.excerpt)).toBeTruthy()
  await click('恢复到待审核')
  await click('确认恢复')
  await waitFor(() => expect(screen.queryByText('暂不发 · 1')).toBeNull())
  expect(await screen.findByText(row.title)).toBeTruthy()
  expect(writes).toEqual([
    { action: 'decline', revision: 'first', confirmed: true, request_id: expect.any(String) },
    { action: 'restore', revision: 'second', confirmed: true, request_id: expect.any(String) }
  ])
})

it('迁移后单独确认关联，刷新本稿并保留待审核状态', async () => {
  const writes: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body: Record<string, unknown> }) => {
    if (path.startsWith('/library/content')) {
      return { compact: true, actions: [], content: [row], has_active: false,
        counts: { drafts: 1, pending: 0, published: 0 } }
    }

    if (path === '/content/article/details') {
      const choice = writes.length ? { decision_offer: { action: 'decline', revision: 'fresh' } }
        : { creative_rebind: { action: 'rebind', revision: 'migration' } }

      return { content: { ...row, body: '两只小爪子。', source_ids: [], policy_version: 1, content_revision: 'import' },
        ...choice, assets: [], sources: [] }
    }

    if (options?.body) { writes.push(options.body) }

    return { state: 'pending_review' }
  })

  render(<MemoryRouter><ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="drafts" /></MemoryRouter>)
  await click('展开全文和图片')
  await click('关联迁移的创作卡')
  const dialog = await screen.findByRole('dialog')
  expect(within(dialog).getByText(/关联后仍需人工审核/)).toBeTruthy()
  fireEvent.click(within(dialog).getByText('取消'))
  expect(writes).toEqual([])
  await click('关联迁移的创作卡')
  await click('确认关联')
  await screen.findByText('这条不发')
  expect(screen.queryByText(/已放入「暂不发」/)).toBeNull()
  expect(screen.getByText('两只小爪子。')).toBeTruthy()
  expect(writes).toEqual([{ action: 'rebind', revision: 'migration', confirmed: true, request_id: expect.any(String) }])
})

it('确认失败时保留提示，重试复用同一个请求编号', async () => {
  const rest = vi.fn().mockRejectedValueOnce(Error('稿件已变化')).mockResolvedValueOnce({ state: 'declined' })
  const done = vi.fn()
  render(<DecisionButton ctx={{ rest } as unknown as PluginContext} done={done} id={row.id}
    offer={{ action: 'decline', revision: 'first' }} title={row.title} />)
  await click('这条不发')
  await click('确认不发')
  expect(await screen.findByText(/稿件已变化/)).toBeTruthy()
  expect(done).not.toHaveBeenCalled()
  await click('确认不发')
  await waitFor(() => expect(done).toHaveBeenCalledTimes(1))
  expect(rest.mock.calls[0]).toEqual(rest.mock.calls[1])
})
