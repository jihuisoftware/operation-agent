import type { PluginContext } from '@hermes/plugin-sdk'
import { expect, it, vi } from 'vitest'

import { writer } from './controller'
import type { Draft } from './types'
import { cachedDraft, draftListRevision, mountDraft, retireOffline } from './workspace'

const {copies} = vi.hoisted(() => ({copies:new Map()}))
vi.mock('./journal', async importOriginal => ({
  ...await importOriginal<object>(),
  journal: async (key:string, value:unknown) => copies.set(key, structuredClone(value))
}))

const draft: Draft = { id:'draft', title:'', document:{type:'doc', content:[{type:'paragraph'}]}, document_version:1,
  original:true, source_ids:[], cover_asset_id:'', updated:'', revision:1, archived:false, origin:{kind:'original'}, policy_version:1 }

it('makes a first local edit discoverable after leaving and permits removal only once detached', async () => {
  const rest = vi.fn()
  const seed = { ...draft, revision: 0 }
  const current = writer({ rest } as unknown as PluginContext, 'local', { draft: seed, dirty: false })
  const leave = mountDraft('local', current)
  const revision = draftListRevision.get()

  current.edit({ title: '原始输入' })
  await expect(retireOffline('local')).rejects.toThrow('请先关闭')
  leave()
  await vi.waitFor(() => expect(draftListRevision.get()).toBeGreaterThan(revision))
  expect(copies.get('local')).toMatchObject({ draft: { title: '原始输入' }, dirty: true })
  await retireOffline('local')
  expect(cachedDraft('local')).toBeUndefined()
  expect(rest).not.toHaveBeenCalled()
})

it('retains typing during a route change and shares the in-flight save on immediate return', async () => {
  let acknowledge!: () => void
  const rest = vi.fn(() => new Promise(resolve => { acknowledge = () => resolve({revision:2, updated:'saved'}) }))
  const current = writer({rest} as unknown as PluginContext, 'topic-a', {draft,dirty:false})
  const leave = mountDraft('topic-a',current)
  current.edit({title:'切换前的输入'})
  leave()
  expect(cachedDraft('topic-a')?.state.get().draft.title).toBe('切换前的输入')
  expect(cachedDraft('topic-b')).toBeUndefined()
  const leaveAgain = mountDraft('topic-a',current)
  await vi.waitFor(() => expect(rest).toHaveBeenCalledOnce())
  acknowledge()
  await current.save()
  leaveAgain()
  await vi.waitFor(() => expect(cachedDraft('topic-a')).toBeUndefined())
})

it('commits the latest offline draft locally before allowing the window to close', async () => {
  const ctx = {rest:vi.fn(async () => {throw new Error('离线')})} as unknown as PluginContext
  const current = writer(ctx, 'offline', {draft,dirty:false})
  const leave = mountDraft('offline',current)
  current.edit({title:'退出前的输入'})
  const saves: Promise<void>[] = []
  window.dispatchEvent(new CustomEvent('hermes-save-documents', {detail:{waitUntil:(save:Promise<void>) => saves.push(save)}}))
  expect(saves).toHaveLength(1)
  await Promise.all(saves)
  expect(copies.get('offline')).toMatchObject({dirty:true,draft:{title:'退出前的输入'}})
  leave()
  current.dispose()
})

it('saves the first article edit on immediate exit without waiting for the timer', async () => {
  const rest = vi.fn().mockResolvedValue({ revision: 1, updated: 'now' })
  const seed = { ...draft, revision: 0, origin: { kind: 'original', content_id: 'post', content_revision: 'v1' } }
  const current = writer({ rest } as unknown as PluginContext, 'exit', { draft: seed, dirty: false })
  const leave = mountDraft('exit', current)

  current.edit({ title: '立即退出' })
  leave()
  await vi.waitFor(() => expect(cachedDraft('exit')).toBeUndefined())
  expect(rest).toHaveBeenCalledOnce()
  expect(rest.mock.calls[0][1].body.first_save.title).toBe('立即退出')
})
