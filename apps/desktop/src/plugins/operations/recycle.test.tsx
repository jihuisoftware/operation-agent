import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { RemoveScope } from './recycle-controls'
import { SimpleSettings } from './simple-settings'
import { WorkGallery } from './work-gallery'
import { $workspaces, ownerKey } from './workspace-state'
import { WritingList } from './writing/list'

vi.mock('@hermes/plugin-sdk', async original => {
  const sdk = await original<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return {
    ...sdk,
    host: { navigate: vi.fn(), state: { requestOwner: atom({ connectionId: 'local', profile: 'one' }) } }
  }
})
const scope = { business_id: 'shop', topic_id: 'coffee' }
const owner = { connectionId: 'local', profile: 'one' }

const state = {
  run_epoch: 2,
  current_business_id: 'shop',
  businesses: [{ id: 'shop', name: '街角', paused: 0, archived: 0, category: '', account: 'a' }],
  topics: [{ id: 'coffee', business_id: 'shop', name: '咖啡', archived: 0 }],
  accounts: []
}

beforeEach(() => {
  $workspaces.set({ [ownerKey(owner)]: { catalog: state, selected: scope } })
})
afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.clearAllMocks()
})

function setup(counts: Record<string, number> = { scheduled: 2 }) {
  let removed = false
  const mutations: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, opts?: { body?: Record<string, unknown> }) => {
    const body = opts?.body

    if (path === '/workspaces') {return { ...state, current_business_id: null, businesses: [], topics: [] }}

    if (path.startsWith('/library/content'))
      {return {
        compact: true,
        content: removed ? [] : [{ id: 'post', title: '手冲指南', created: '2026-12-12', asset_ids: [] }]
      }}

    if (path.startsWith('/content/writing-drafts'))
      {return { items: removed ? [] : [{ id: 'draft', revision: 3, title: '咖啡豆', updated: '2026-12-12' }] }}

    if (path !== '/workspaces/trash') {throw Error(path)}

    if (!body)
      {return {
        items: removed
          ? []
          : [{ id: 'entry', kind: 'business', name: '街角', created: '2026-12-01', expires: '2026-12-31' }],
        records: []
      }}

    if (body.action === 'preview') {return { name: '街角', ticket: 'checked', counts }}
    mutations.push(body)
    removed = body.action !== 'restore'

    return { id: 'entry' }
  })

  return { ctx: { rest } as unknown as PluginContext, mutations }
}

it('removes a writing draft with one click and restores it with undo', async () => {
  const { ctx, mutations } = setup()
  render(<WritingList ctx={ctx} />)
  fireEvent.click(await screen.findByRole('button', { name: '删除草稿：咖啡豆' }))
  fireEvent.click(await screen.findByText('撤销删除'))
  await waitFor(() => expect(mutations).toHaveLength(2))
  expect(mutations[0]).toMatchObject({
    ...scope,
    items: [{ kind: 'draft', id: 'draft', revision: 3 }],
    ticket: 'checked'
  })
  expect(mutations[1]).toMatchObject({ ...scope, action: 'restore', id: 'entry' })
  await screen.findByText('咖啡豆')
})

it('requires confirmation for the exact batch and can cancel without mutation', async () => {
  const { ctx, mutations } = setup()
  render(<WorkGallery ctx={ctx} />)
  fireEvent.click(await screen.findByText('多选'))
  fireEvent.click(screen.getByText(/全选当前作品/))
  fireEvent.click(screen.getByRole('button', { name: '删除所选（2）' }))
  await screen.findByText(/项排期或待发布任务/)
  fireEvent.click(screen.getByText('取消'))
  expect(mutations).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: '删除所选（2）' }))
  fireEvent.click(await screen.findByText('确认删除'))
  await screen.findByText('撤销删除')
  expect(mutations).toHaveLength(1)
  expect(mutations[0]).toMatchObject({
    action: 'delete',
    ...scope,
    items: expect.arrayContaining([
      { kind: 'content', id: 'post' },
      { kind: 'draft', id: 'draft', revision: 3 }
    ])
  })
})

it('warns about pending phone work and teaching records before deleting a topic', async () => {
  const { ctx, mutations } = setup({ pending_phone: 2, web_lessons: 3, phone_lessons: 4, phone_shares: 5 })
  render(<RemoveScope business="shop" ctx={ctx} topic="coffee" />)
  fireEvent.click(screen.getByRole('button', { name: '删除主题：咖啡' }))
  const dialog = await screen.findByRole('dialog')
  expect(dialog.textContent).toContain('2 项手机试跑或存卡待核对')
  expect(dialog.textContent).toContain('3 条网页教学记录')
  expect(dialog.textContent).toContain('4 条手机教学记录')
  expect(dialog.textContent).toContain('5 条手机分享记录')
  expect(dialog.textContent).toContain('原手机')
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(mutations).toEqual([])
})

it('returns to the welcome screen after deleting the active business', async () => {
  const { ctx, mutations } = setup()
  render(<RemoveScope business="shop" ctx={ctx} />)
  fireEvent.click(screen.getByRole('button', { name: '删除业务：街角' }))
  fireEvent.click(await screen.findByText('确认删除'))
  await waitFor(() => expect(host.navigate).toHaveBeenCalledWith('/assistant-home'))
  expect(mutations[0]).toMatchObject({ kind: 'business', business_id: 'shop', action: 'delete' })
  expect($workspaces.get()[ownerKey(owner)].selected).toBeUndefined()
})

it('opens trash with no selected workspace and asks again before permanent deletion', async () => {
  $workspaces.set({})
  const { ctx, mutations } = setup()
  render(
    <MemoryRouter initialEntries={['/operations/preferences?view=trash']}>
      <SimpleSettings ctx={ctx} />
    </MemoryRouter>
  )
  fireEvent.click(await screen.findByRole('button', { name: '彻底删除：街角' }))
  expect(mutations).toHaveLength(0)
  fireEvent.click(screen.getByText('确认彻底删除'))
  await screen.findByText('回收站是空的')
  expect(mutations).toEqual([{ action: 'purge', id: 'entry', confirmed: true }])
})
