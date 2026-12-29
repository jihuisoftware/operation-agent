import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ModuleFields } from './blueprint-fields'
import { BrowserExecution } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { collectionScript, readInventory } from './collection-page'
import { OrganizedLibrary } from './organized-library'
import { selectMode, workMode } from './plan-config'
import { catalog } from './plan-fixtures'
import type { Guest } from './types'

afterEach(() => {
  cleanup()
  globalThis.document.body.replaceChildren()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('switches an automatic plan to research and writing only', () => {
  const next = selectMode(selectMode(catalog().policy, 'automatic'), 'peer')
  expect(workMode(next)).toBe('peer')
  expect(Object.keys(next.modules).filter(key => next.modules[key]).sort()).toEqual(['content', 'peer_study', 'topics'])
})

it('enables peer study without enabling web collection, publishing or comments', () => {
  const { policy } = catalog('荷兰猪')
  const change = vi.fn()
  const view = render(<ModuleFields onChange={change} policy={policy} />)
  fireEvent.click(screen.getByRole('checkbox', { name: '运营研究' }))
  const next = change.mock.calls[0][0]
  expect(next.modules).toEqual({ ...policy.modules, peer_study: true })
  view.rerender(<ModuleFields onChange={change} policy={next} />)
  expect(screen.getByText(/无需开启资料整理/)).toBeTruthy()
})

it('ranks only visible peer cards, keeping missing counts distinct and ordinary search unchanged', () => {
  const target = 'https://www.xiaohongshu.com/search_result?keyword=test'
  vi.stubGlobal('location', new URL(target))
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue(Object.assign([new DOMRect()], { item: () => new DOMRect() }))

  const card = (id: string, likes: string, user = 'other') =>
    '<section class="note-item"><a href="/search_result/' + id.repeat(24) + '?xsec_token=test">Note</a>' +
    '<a href="/user/profile/' + user + '">Author</a><div class="like-wrapper"><span class="count">' +
    likes + '</span></div></section>'

  globalThis.document.body.innerHTML = card('a', '赞') + card('b', '0') + card('c', '1,222') + card('d', '1.2万') +
    card('e', '5万', 'me') + '<aside>' + card('f', '9万') + '</aside>'
  const read = (peer: boolean) => new Function('return ' + collectionScript({ target, limit: 4, peer, account_id: 'me' }))()
  const result = read(true)

  expect(result.samples).toEqual(['1.2万', '1222', '0', ''].map((likes, index) => ({ id: 'dcba'[index].repeat(24), likes })))
  expect(result.urls[0]).toContain('d'.repeat(24))
  expect(read(false).samples).toBeUndefined()
  expect(read(false).urls[0]).toContain('a'.repeat(24))
})

it('shows writing ideas separately from the original summary without starting a new search', async () => {
  const rest = vi.fn(async () => ({
    topic: '荷兰猪', matching: 1, categories: {}, next_cursor: null,
    items: [{ id: 'r', source_id: 's', title: '换窝观察', summary: '原文介绍换窝的过程', relevant: true,
      category: '案例经验', keywords: [], facts: [], opinions: [], uncertainties: [], url: 'https://example.org',
      source_day: '2026-12-24', created: '2026-12-24T10:00:00Z',
      peer_study: { likes: '', day: '2026-12-28', technique: '通过提问开头', angle: '从小动作切入' } }]
  }))

  render(<OrganizedLibrary ctx={{ rest } as unknown as PluginContext} peers />)
  expect(await screen.findByText('通过提问开头')).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/organized-sources?q=&category=' + encodeURIComponent('运营研究') + '&cursor=0')
  expect(screen.getByText(/点赞未显示/)).toBeTruthy()
  expect(screen.queryByText('待整理')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '查看研究详情与来源' }))
  expect(await screen.findByText('原文介绍换窝的过程')).toBeTruthy()
})

it('accepts the secure search URL with a trailing slash only for the original keyword', () => {
  const target = 'https://www.xiaohongshu.com/search_result/?keyword=test'
  const run = new Function('return ' + collectionScript({ target, peer: true, limit: 3, account_id: 'me' }))

  globalThis.document.body.innerHTML = '<div class="empty-container">暂无笔记</div>'

  for (const url of [target, target.replace('/?', '?')]) {
    vi.stubGlobal('location', new URL(url))
    expect(run()).toMatchObject({ ready: true, urls: [], samples: [] })
  }

  for (const url of [target.replace('https:', 'http:'), target + '&keyword=other', target.replace('test', 'other')]) {
    vi.stubGlobal('location', new URL(url))
    expect(run().error).toBeTruthy()
  }
})

it('starts peer search on the canonical HTTPS path without enabling web collection', async () => {
  const payload = { readonly_inventory: 'xiaohongshu_peers', account_id: 'me', operation: 'search', keyword: '荷兰猪', limit: 5 }
  const guest = { getURL: () => 'https://www.xiaohongshu.com/explore' } as Guest
  const execution = new BrowserExecution({ id: 'peer', kind: 'account', payload, expires: Date.now() / 1000 + 60 }, guest)
  const navigate = vi.fn(async () => {})

  try {
    await readInventory(execution, { research: false, peer_study: true }, navigate, async () => ({ ready: true, urls: [], samples: [] }))
    expect(navigate).toHaveBeenCalledWith('https://www.xiaohongshu.com/search_result/?keyword=' + encodeURIComponent('荷兰猪'))
  } finally {
    execution.finish()
  }
})

it('reports insecure redirects before any document read even with a blank browser error', async () => {
  const events = new EventTarget()
  const target = 'https://www.xiaohongshu.com/search_result/?keyword=test'

  const guest = Object.assign(events, {
    getURL: () => 'https://www.xiaohongshu.com/explore',
    loadURL: async () => {
      events.dispatchEvent(Object.assign(new Event('did-fail-load'), {
        errorCode: -2, errorDescription: '', isMainFrame: true, validatedURL: target.replace('https:', 'http:')
      }))
    }
  }) as unknown as Guest

  await expect(navigateGuest(guest, target)).rejects.toThrow(/非 HTTPS.*-2/)
})
