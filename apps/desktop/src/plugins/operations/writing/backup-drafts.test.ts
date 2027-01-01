import type { PluginContext } from '@hermes/plugin-sdk'
import { expect, it, vi } from 'vitest'

import { checkBackupDrafts } from './backup-drafts'
import { writer } from './controller'
import { blankDraft } from './types'
import { mountDraft, retireOffline } from './workspace'

const { visit, persist } = vi.hoisted(() => ({ visit: vi.fn(), persist: vi.fn() }))
vi.mock('./journal', async load => ({
  ...await load<object>(), visitBusinessCopies: visit, journal: persist
}))

it('reports retained input even if local storage is unavailable and never flushes it to the backend', async () => {
  const rest = vi.fn()
  const owner = JSON.stringify(['local', 'test'])
  const key = JSON.stringify([JSON.stringify([owner, 'business', 't']), 'd'])
  const session = writer({ rest } as unknown as PluginContext, key, { draft: blankDraft('d'), dirty: false })
  const leave = mountDraft(key, session)

  try {
    session.edit({ title: '暂存失败后的输入' })
    await session.checkpoint()
    persist.mockClear()
    visit.mockRejectedValueOnce(new Error('storage unavailable'))
    const result = await checkBackupDrafts(owner, 'business')

    expect(result.unavailable).toBe(true)
    expect(result.drafts).toMatchObject([{ id: 'd', topic: 't', title: '暂存失败后的输入', first: true }])
    expect(await checkBackupDrafts(owner, 'other')).toEqual({ drafts: [], unavailable: false })
    expect(rest).not.toHaveBeenCalled()
    expect(persist).not.toHaveBeenCalled()
  } finally {
    leave()
    await retireOffline(key)
  }
})

it('never directs a foreign pending edit to a clean window', async () => {
  const owner = JSON.stringify(['local', 'test'])
  const key = JSON.stringify([JSON.stringify([owner, 'business', 't']), 'd'])
  const draft = { ...blankDraft('d'), title: '上次保存的内容', revision: 1 }

  visit.mockImplementationOnce((_prefix, collect) => {
    collect(key, { draft, dirty: false }, true)
    collect(key, { draft: { ...draft, title: '另一窗口的改动' }, dirty: true }, false)
  })
  const result = await checkBackupDrafts(owner, 'business')

  expect(result.drafts).toMatchObject([{ copies: 1, canOpen: false, title: '另一窗口的改动' }])
})
