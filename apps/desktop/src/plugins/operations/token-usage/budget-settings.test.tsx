import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { $workspaces, chooseScope, type WorkspaceCatalog } from '../workspace-state'

import { TokenUsagePage } from './page'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'one' }) } } }
})
const owner = { connectionId: 'local', profile: 'one' }
const owners = host.state.requestOwner as WritableAtom<typeof owner>
afterEach(() => { cleanup(); $workspaces.set({}); owners.set(owner) })

const catalog: WorkspaceCatalog = {
  businesses: [{ id: 'a', name: '门店', archived: 0, category: '', paused: 0, account: 'account' }],
  topics: [{ business_id: 'a', id: 't', name: '咖啡', archived: 0 }, { business_id: 'a', id: 'old', name: '历史', archived: 1 }],
  accounts: []
}

const summary = { totals: { total_tokens: 1 }, groups: { business: [], model: [], provider: [], module: [], topic: [{ id: 'old', label: '历史' }] }, trend: [], until: 5 }

it('keeps edits through statistics refresh and filtering, and scopes budget writes to the workspace', async () => {
  const snapshot = { version: 1, config: { tokens: 1_000_000 } }

  const rest = vi.fn(async (path: string, options?: { method?: string; body?: unknown }) => {
    if (path.startsWith('/usage/summary')) {return summary}

    if (path.startsWith('/usage/tasks')) {return { items: [] }}

    if (path === '/workspaces') {return catalog}

    return options?.method === 'PUT' ? { ...snapshot, version: 2 } : snapshot
  })

  render(<TokenUsagePage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(screen.getByText('预算设置'))
  const input = await screen.findByRole('spinbutton', { name: '当前主题每日上限（百万 Token）' }) as HTMLInputElement
  expect(screen.getByText('门店 / 咖啡')).toBeTruthy()
  fireEvent.change(input, { target: { value: '2.5' } })
  fireEvent.change(screen.getByRole('combobox', { name: '筛选主题' }), { target: { value: 'old' } })
  fireEvent.click(screen.getByRole('button', { name: '刷新' }))
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.includes('filter_topic=old'))).toBe(true))
  expect(input.value).toBe('2.5')
  fireEvent.click(screen.getByRole('button', { name: '保存主题预算' }))
  await screen.findByText('主题预算已保存')
  expect(rest).toHaveBeenCalledWith('/model-budget/topic?business_id=a&topic_id=t', {
    owner, method: 'PUT', body: { version: 1, config: { tokens: 2_500_000 } }
  })
  act(() => chooseScope(owner, { business_id: 'a', topic_id: 'old' }, false))
  await screen.findByText('门店 / 历史（已归档，只读）')
  expect(screen.queryByRole('button', { name: '保存主题预算' })).toBeNull()
  expect(screen.getByRole('button', { name: '保存共享预算' })).toBeTruthy()
})

it('discards a previous Profile response while the new Profile loads its own budget', async () => {
  let finish!: (v: unknown) => void

  const rest = vi.fn(async (path: string, options: { owner: typeof owner }) => {
    if (path.startsWith('/usage/summary')) {return summary}

    if (path.startsWith('/usage/tasks')) {return { items: [] }}

    if (path === '/workspaces') {return catalog}

    if (path.startsWith('/model-budget/topic') && options.owner.profile === 'one') {
      return new Promise(resolve => { finish = resolve })
    }

    return { version: 3, config: { tokens: 8_000_000 } }
  })

  render(<TokenUsagePage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(screen.getByText('预算设置'))
  await waitFor(() => expect(finish).toBeTypeOf('function'))
  act(() => owners.set({ ...owner, profile: 'two' }))
  fireEvent.click(screen.getByText('预算设置'))
  const input = await screen.findByRole('spinbutton', { name: '当前主题每日上限（百万 Token）' }) as HTMLInputElement
  await act(async () => finish({ version: 1, config: { tokens: 0 } }))
  expect(input.value).toBe('8')
})
