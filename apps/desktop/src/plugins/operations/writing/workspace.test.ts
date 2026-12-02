import type { PluginContext } from '@hermes/plugin-sdk'
import { expect, it, vi } from 'vitest'
import { writer } from './controller'
import type { Draft } from './types'
import { cachedDraft, mountDraft } from './workspace'

const {copies} = vi.hoisted(() => ({copies:new Map()}))
vi.mock('./journal', () => ({journal: async (key:string, value:unknown) => copies.set(key, structuredClone(value))}))
const draft: Draft = { id:'draft', title:'', document:{type:'doc', content:[{type:'paragraph'}]}, document_version:1,
  original:true, source_ids:[], cover_asset_id:'', updated:'', revision:1, archived:false, origin:{kind:'original'}, policy_version:1 }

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
