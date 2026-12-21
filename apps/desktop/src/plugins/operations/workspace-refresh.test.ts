import type { PluginContext } from '@hermes/plugin-sdk'
import { afterEach, expect, it, vi } from 'vitest'

import { changePlatform, checkPlatform } from './manual-platforms'
import {
  $workspaces, loadWorkspaces, ownerKey, savePullPlatforms, updateTopicName, type WorkspaceCatalog
} from './workspace-state'

const owner = { connectionId: 'local', profile: 'p', business_id: 'b', account_id: 'a' }
const scope = { business_id: 'b', topic_id: 't' }
const page = { id: 'site', name: '社区', url: 'https://community.example/' }
const slot = { id: 'a', identity: '', conflict: '', held: 0 }

const original: WorkspaceCatalog = {
  businesses: [{ id: 'b', account: 'a', name: '业务', category: '', archived: 0, paused: 0 }],
  topics: [{ id: 't', business_id: 'b', name: '原主题', archived: 0 }],
  accounts: [slot], pull_platforms: ['weibo']
}

function refresh() {
  let release!: (catalog: WorkspaceCatalog) => void
  const pending = new Promise<WorkspaceCatalog>(resolve => { release = resolve })

  const rest = vi.fn(async (path: string, options: { method?: string }) => {
    if (options.method === 'POST') { return { manual_platforms: [page] } }

    if (path === '/workspaces/pull-platforms') { return { pull_platforms: ['zhihu'] } }

    return pending
  })

  const ctx = { rest } as unknown as PluginContext
  $workspaces.set({ [ownerKey(owner)]: { selected: scope, catalog: original } })
  const request = loadWorkspaces(ctx, owner)

  return { ctx, release, request }
}

afterEach(() => { $workspaces.set({}) })

it('never confirms a lost save from cache after a failed read or from the masked origin of an old private link', async () => {
  const rest = vi.fn()
    .mockResolvedValueOnce({ ...original, accounts: [{ ...slot, manual_platforms: [page] }] })
    .mockRejectedValueOnce(new Error('离线'))
    .mockResolvedValueOnce({ ...original, accounts: [{ ...slot, manual_platforms: [
      { ...page, url: page.url + '?token=FixtureOnly' }
    ] }] })

  const ctx = { rest } as unknown as PluginContext
  await loadWorkspaces(ctx, owner)
  await expect(checkPlatform(ctx, owner, page.name, page.url)).rejects.toThrow('暂时无法读取')
  await expect(checkPlatform(ctx, owner, page.name, page.url)).rejects.toThrow('未找到')
  expect(JSON.stringify($workspaces.get())).not.toContain('FixtureOnly')
  expect(rest.mock.calls.every(([, options]) => !options.method)).toBe(true)
})

it('publishes acknowledged platform and inbox saves before a stalled read and keeps fresher unrelated fields', async () => {
  const { ctx, release, request } = refresh()
  const catalog = () => $workspaces.get()[ownerKey(owner)].catalog!

  const saved = Promise.all([
    changePlatform(ctx, owner, { action: 'add_platform', name: page.name, url: page.url }),
    savePullPlatforms(ctx, owner, ['zhihu'])
  ])

  try {
    await vi.waitFor(() => {
      expect(catalog().accounts[0].manual_platforms).toEqual([page])
      expect(catalog().pull_platforms).toEqual(['zhihu'])
    })
  } finally {
    release({ ...original, accounts: [{ ...slot, held: 2 }, { ...slot, id: 'other' }] })
    await Promise.all([saved, request])
  }

  expect(catalog().accounts).toEqual([{ ...slot, held: 2, manual_platforms: [page] }, { ...slot, id: 'other' }])
  expect(catalog().pull_platforms).toEqual(['zhihu'])
  await loadWorkspaces({ rest: async () => original } as unknown as PluginContext, owner)
  expect(catalog().accounts).toEqual([slot])
  expect(catalog().pull_platforms).toEqual(['weibo'])
})

it('keeps a confirmed topic rename across the older read without recreating a removed account', async () => {
  const { ctx, release, request } = refresh()
  const save = changePlatform(ctx, owner, { action: 'add_platform', name: page.name, url: page.url })
  updateTopicName(owner, scope, '确认后的主题')
  release({ ...original, accounts: [], topics: [...original.topics, { ...original.topics[0], id: 'second' }] })
  await Promise.all([request, save])
  const catalog = $workspaces.get()[ownerKey(owner)].catalog!
  expect(catalog.accounts).toEqual([])
  expect(catalog.topics.map(topic => topic.name)).toEqual(['确认后的主题', '原主题'])
})
