import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { EvidenceStorage } from './evidence-storage'
import { $workspaces, ownerKey, type WorkspaceCatalog } from './workspace-state'
import { checkBackupDrafts, type DraftCheck } from './writing/backup-drafts'

vi.mock('@hermes/plugin-sdk', async () => {
  const sdk = await vi.importActual<Record<string, unknown>>('@hermes/plugin-sdk')
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'writing' }) }, navigate: vi.fn() } }
})
vi.mock('./writing/backup-drafts', () => ({ checkBackupDrafts: vi.fn() }))

const owner = host.state.requestOwner as WritableAtom<{ connectionId: string; profile: string }>
const scan = vi.mocked(checkBackupDrafts)
const saved = { drafts: [], unavailable: false }
const local = { id: 'd', topic: 'peer', title: '本机手记', first: true, pending: false, copies: 1, canOpen: true }
const issue = { drafts: [local], unavailable: false }
const create = '创建并校验本地备份'
const proceed = '仅备份后台已保存内容'
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))

afterEach(() => {
  cleanup()
  $workspaces.set({})
  owner.set({ connectionId: 'local', profile: 'writing' })
  vi.resetAllMocks()
})

function setup() {
  const catalog = { topics: [{ id: 'peer', business_id: 'b', name: '春季', archived: 0 }] } as WorkspaceCatalog
  $workspaces.set({ [ownerKey(owner.get())]: { selected: { business_id: 'b', topic_id: 'self' }, catalog } })

  const backup = vi.fn(async () => ({ location: '/tmp/local.zip', topics: 2, bytes: 1024, pending: 1 }))

  const rest = vi.fn(async (path: string) => {
    if (path === '/evidence-storage/backup') {return backup()}

    return { settings: { days: 30, automatic: false }, database_bytes: 10, reusable_bytes: 0, categories: [] }
  })

  render(<EvidenceStorage ctx={{ rest } as unknown as PluginContext} expanded />)
  fireEvent.click(screen.getByText('备份整个业务'))

  return { rest, backup }
}

it('opens the affected sibling topic without saving automatically or creating an archive', async () => {
  scan.mockResolvedValue(issue)
  const { backup } = setup()
  click(create)
  await screen.findByText('春季 · 本机手记')
  expect(scan).toHaveBeenCalledWith(ownerKey(owner.get()), 'b')
  click(/打开草稿/)
  expect(host.navigate).toHaveBeenCalledWith('/create?new=d&business_id=b&topic_id=peer')
  expect(backup).not.toHaveBeenCalled()
})

it('rechecks before an explicit partial backup, refreshes changed warnings and submits only once', async () => {
  const changed = { drafts: [{ ...local, copies: 2, pending: true, canOpen: false }], unavailable: false }
  scan.mockResolvedValueOnce(issue).mockResolvedValue(changed)
  const { rest, backup } = setup()
  click(create)
  fireEvent.click(await screen.findByText(proceed))
  await screen.findByText(/草稿状态已变化/)
  expect(screen.queryByRole('button', { name: /打开草稿/ })).toBeNull()
  expect(backup).not.toHaveBeenCalled()
  click(proceed)
  await screen.findByText(/未包含本机未同步的修改.*\/tmp\/local.zip/)
  expect(screen.getByText(/1 项迁移记录待核对/)).toBeTruthy()
  expect(backup).toHaveBeenCalledOnce()
  expect(rest).toHaveBeenCalledWith('/evidence-storage/backup', { method: 'POST', timeoutMs: 300000 })
  expect(screen.queryByText(proceed)).toBeNull()
})

it('retains the archive location and warns about edits first observed after packaging', async () => {
  scan.mockResolvedValueOnce(saved).mockResolvedValue({ drafts: [{ ...local, first: false }], unavailable: false })
  const { backup } = setup()
  click(create)
  await screen.findByText(/未包含本机未同步的修改/)
  click(/打开草稿/)
  expect(host.navigate).toHaveBeenCalledWith('/create?draft=d&business_id=b&topic_id=peer')
  expect(backup).toHaveBeenCalledOnce()
})

it('does not silently assume an unreadable journal is empty and allows rechecking', async () => {
  scan.mockResolvedValueOnce({ drafts: [], unavailable: true }).mockResolvedValue(saved)
  const { backup } = setup()
  click(create)
  await screen.findByText(/无法完整读取本机草稿/)
  expect(backup).not.toHaveBeenCalled()
  click('重新核对并备份')
  await screen.findByText(/备份位于后台所在电脑/)
  expect(screen.queryByText(/未包含本机未同步的修改/)).toBeNull()
  expect(backup).toHaveBeenCalledOnce()
})

it('discards a delayed journal read when the profile changes', async () => {
  let resolve!: (result: DraftCheck) => void
  scan.mockImplementation(() => new Promise(done => { resolve = done }))
  const { backup } = setup()
  click(create)
  await waitFor(() => expect(scan).toHaveBeenCalledOnce())
  act(() => owner.set({ connectionId: 'local', profile: 'other' }))
  await act(async () => { resolve(saved) })
  expect(backup).not.toHaveBeenCalled()
  expect(screen.queryByText(/本机手记/)).toBeNull()
})
