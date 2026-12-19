import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { TransferChecks } from './transfer-checks'
import { $workspaces } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'one' }) } } }
})

const owner = { connectionId: 'local', profile: 'one' }
const active = host.state.requestOwner as WritableAtom<typeof owner>
const business = { id: 'shop', name: '店铺', archived: 0, paused: 1, category: '', account: 'slot', transfer_checks: { pending: 1, total: 1 } }

const record = { id: 'record', operation: 'publish', day: '2026-12-20', state: 'pending', title: '选豆指南',
  reference: '123456', topic: '咖啡', identified: 1, reviewed: '' }

afterEach(() => {
  cleanup()
  active.set(owner)
  $workspaces.set({})
})

it.each(['已提交', '未提交'])('requires a separate confirmation for %s and never resumes a restored business', async outcome => {
  const state = outcome === '已提交' ? 'applied' : 'absent'

  const rest = vi.fn(async (path: string, options: { body?: { action: string } }) => {
    if (path === '/workspaces') { return { businesses: [business], accounts: [], topics: [] } }

    if (options.body?.action === 'resolve') {
      return { items: [{ ...record, state, reviewed: '2026-12-20' }], counts: { [state]: 1 }, page: 0 }
    }

    return { items: [record], counts: { pending: 1 }, page: 0 }
  })

  render(<TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('查看迁移记录'))
  await screen.findByText('选豆指南')
  fireEvent.click(screen.getByText(outcome))
  fireEvent.click(screen.getByText('取消'))
  expect(rest).toHaveBeenCalledOnce()
  fireEvent.click(screen.getByText(outcome))
  fireEvent.click(screen.getByText('确认记录结果'))
  await screen.findByText(/已人工核对/)
  expect(rest).toHaveBeenCalledWith('/workspaces/transfer-checks', {
    method: 'POST', owner, body: { action: 'resolve', id: 'record', business: 'shop', outcome: state, epoch: 7 }
  })
  expect(rest.mock.calls.map(([, options]) => options.body?.action).filter(Boolean)).toEqual(['list', 'resolve'])
})

it('does not display a late response in a replacement profile', async () => {
  let resolve!: (result: unknown) => void
  const rest = vi.fn(() => new Promise(done => { resolve = done }))
  render(<TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  active.set({ ...owner, profile: 'other' })
  await act(async () => resolve({ items: [record], counts: { pending: 1 }, page: 0 }))
  expect(screen.queryByText('选豆指南')).toBeNull()
})
