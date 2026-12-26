import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ArticleLessonPanel } from './article-lesson'
import * as reader from './article-reader'
import type { ArticleResponse } from './article-reader'
import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'

afterEach(cleanup)

const first = { route: 'ja/community/posts', layout: 'article-body' as const }

const current = {
  revision: 8, session: 'current', article: {
    protocol: 1, rule: { route: 'post', layout: 'main' as const }, version: 3,
    passes: 2, supports_history: true, previous: first
  }
}

function setup() {
  const guest = Object.assign(new EventTarget(), { executeJavaScript: vi.fn(), loadURL: vi.fn() }) as unknown as Guest
  const update = vi.fn()

  const restored = { ...current, revision: 9, article: {
    protocol: 2, rule: first, version: 4, restored_from: 1, passes: 0, supports_history: true
  } }

  const api = vi.fn(async (action: string, _fields: Record<string, unknown>): Promise<ArticleResponse> => {
    if (action === 'article_history') {
      return { ...current, article_history: [
        { version: 2, passes: 1, blocked: false, rule: current.article.rule },
        { version: 1, passes: 2, blocked: true, rule: first, verified_at: '2026-12-20T11:02:00Z' }
      ] }
    }

    return restored
  })

  const task = (action: (page: LessonPage) => Promise<void>) => action({
    origin: 'https://example.org', site: 'books', guest, assertCurrent: vi.fn()
  })

  const panel = (state: ArticleResponse) => <ArticleLessonPanel api={api} busy={false} current={state} guest={guest}
    task={task} topic="阅读" update={update} />

  return { guest, api, update, panel, restored }
}

it('keeps draft corroboration opt-in, consumes the preview and does not save or claim publication', async () => {
  const { guest, api, update } = setup()
  const preview = { preview: 'token', path: '/post/tea', title: '手冲', text: '一篇关于手冲的公开文章' }
  const result: ArticleResponse = { ...current, draft_check: { state: 'matched', observed_at: '2026-12-22T00:00:00Z' } }

  const inspect = vi.spyOn(reader, 'inspectArticle')
    .mockResolvedValueOnce({ candidate: undefined, preview, result: { ...current, draft_available: true } })
    .mockResolvedValueOnce({ result })

  try {
    const task = (run: (page: LessonPage) => Promise<void>) => run({
      origin: 'https://example.org', site: 'manual-test', guest, assertCurrent: vi.fn()
    })

    render(<ArticleLessonPanel api={api} busy={false} current={current} guest={guest}
      recent={{ search: 'one', ids: ['post_tea'] }} task={task} topic="阅读" update={update} />)
    expect(screen.queryByText('核对网页草稿填写记录')).toBeNull()
    fireEvent.click(screen.getByText('仅预览当前正文'))
    const button = await screen.findByText('核对网页草稿填写记录')
    expect(inspect).toHaveBeenCalledTimes(1)
    fireEvent.click(button)
    await waitFor(() => expect(update).toHaveBeenCalledWith(result, expect.stringMatching(/一致.*未登记发布/)))
    expect(inspect.mock.calls[1][5]).toEqual({ ...preview, draft: true })
    expect(screen.queryByText('确认公开并加入资料库')).toBeNull()
    expect(api).not.toHaveBeenCalled()
  } finally {
    inspect.mockRestore()
  }
})

it('explains a saved layout requiring a newer backend without offering unsupported actions', () => {
  const { panel, api, guest } = setup()
  const rule = { route: 'post', layout: 'main-header-body' as const }
  const state = { ...current.article, rule }
  const view = render(panel({ ...current, article: state }))

  expect(screen.getByRole('status').textContent).toContain('正文版式')
  expect(screen.queryByRole('button')).toBeNull()
  view.rerender(panel({ ...current, article: { ...state, protocol: 3, layouts: [rule.layout] } }))
  expect(screen.getByText(/主区域页头和单独标记的正文区/)).toBeTruthy()
  expect(api).not.toHaveBeenCalled()
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
})

it('compares earlier layouts and requires an explicit version choice without reading a page', async () => {
  const { panel, guest, update, api, restored } = setup()
  const view = render(panel(current))

  expect(api).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '正文历史版本' }))
  const choose = await screen.findByRole('button', { name: '回退到正文版本 1' })

  expect(screen.queryByRole('button', { name: '回退到正文版本 2' })).toBeNull()
  expect(screen.getByText(/试跑 1\/2/)).toBeTruthy()
  fireEvent.click(choose)
  expect(screen.getByRole('dialog').textContent).toContain('/ja/community/posts/')
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(api).toHaveBeenCalledTimes(1)
  fireEvent.click(choose)
  fireEvent.click(screen.getByRole('button', { name: '恢复并重新验证' }))
  await waitFor(() => expect(update).toHaveBeenCalledWith(restored, expect.stringContaining('重新搜索'), true))
  expect(api.mock.calls).toEqual([['article_history', { revision: 8 }], ['article_revert', { revision: 8, version: 1 }]])
  view.rerender(panel(restored))
  expect(screen.getByText(/从正文版本 1 回退/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '仅预览当前正文' })).toBeNull()
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  expect(guest.loadURL).not.toHaveBeenCalled()
})

it('discards the confirmation on a window change and keeps single-step recovery with a legacy backend', async () => {
  const { panel, api } = setup()
  const view = render(panel(current))

  fireEvent.click(screen.getByRole('button', { name: '正文历史版本' }))
  fireEvent.click(await screen.findByRole('button', { name: '回退到正文版本 1' }))
  view.rerender(panel({ ...current, session: 'other' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByRole('button', { name: '回退到正文版本 1' })).toBeNull()
  view.rerender(panel({ revision: 8, article: { protocol: 1, version: 2, previous: first, rule: current.article.rule } }))
  expect(screen.queryByText('正文历史版本')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '回退正文步骤' }))
  fireEvent.click(screen.getByRole('button', { name: '恢复并重新验证' }))
  expect(api).toHaveBeenLastCalledWith('article_restore', { revision: 8 })
})
