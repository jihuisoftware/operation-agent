import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ArticleLessonPanel } from './article-lesson'
import type { ArticleResponse } from './article-reader'
import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'

afterEach(cleanup)

const origin = 'https://library.example'
const path = '/post/tea'

function panel(options: { legacy?: boolean; navigate?: boolean; revoked?: boolean } = {}) {
  const { legacy, navigate, revoked } = options

  const current: ArticleResponse = {
    session: 'lesson', revision: 8, article: { protocol: 1, wait_for_body: true,
      supports_layout_recheck: !legacy, passes: 2, version: 1, rule: { route: 'post', layout: 'article' } }
  }

  let layout = 'main'
  let turn = 0
  let observing = false

  const executeJavaScript = vi.fn(async () => {
    if (!observing) {return false}
    observing = false

    return { layout }
  })

  const guest = Object.assign(new EventTarget(), {
    getURL: () => origin + path, executeJavaScript, loadURL: vi.fn()
  }) as unknown as Guest

  const failure = vi.fn()
  const update = vi.fn()

  const task = (run: (page: LessonPage) => Promise<void>) =>
    run({ origin, guest, site: 'manual-fiction', assertCurrent: vi.fn() }).catch(failure)

  const api = vi.fn(async (action: string, fields: Record<string, unknown>): Promise<ArticleResponse> => {
    if (['article_propose', 'article_begin', 'article_recheck'].includes(action)) {
      turn++

      return { ...current, mode: 'teach', attempt: 'check-' + turn, phase: 'ready', expires: Date.now() / 1000 + 5 }
    }

    if (action === 'article_observe') {
      if (turn === 2 && revoked) {throw Error('当前账号已变化')}
      observing = true

      return { ...current, mode: 'teach', attempt: 'check-' + turn, phase: 'observe', expires: Date.now() / 1000 + 3 }
    }

    if (action === 'article_finish') {
      if (turn === 2 && navigate) {guest.dispatchEvent(new Event('did-navigate-in-page'))}

      return { ...current, candidate: 'candidate-' + turn }
    }

    if (action === 'article_adopt') {
      expect(fields.candidate).toBe('candidate-2')

      return { ...current, revision: 9, article: { ...current.article!, version: 2, passes: 0, rule: { route: 'post', layout: 'main' } } }
    }

    if (action === 'cancel') {return current}
    throw Error('无关请求')
  })

  render(<ArticleLessonPanel api={api} busy={false} current={current} guest={guest}
    recent={{ search: 'one', ids: ['post_tea'] }} task={task} topic="茶" update={update} />)
  fireEvent.click(screen.getByRole('button', { name: '重新示范正文' }))

  return { api, update, failure, guest, change: () => { layout = 'article' } }
}

it.each([false, true])('only adopts a freshly matching structure, legacy=%s', async legacy => {
  const { api, failure, update, guest } = panel({ legacy })
  const confirm = await screen.findByRole('button', { name: '确认正文步骤' })

  expect(screen.getByText(/不读取标题和正文/)).toBeTruthy()
  fireEvent.click(confirm)
  await waitFor(() => expect(update).toHaveBeenCalledTimes(2))
  expect(failure).not.toHaveBeenCalled()
  expect(api.mock.calls.map(([name]) => name)).toEqual([
    legacy ? 'article_begin' : 'article_propose', 'article_observe', 'article_finish',
    legacy ? 'article_begin' : 'article_recheck', 'article_observe', 'article_finish', 'article_adopt'
  ])

  if (!legacy) {
    expect(api.mock.calls[3][1]).toEqual({ revision: 8, search: 'one', path, layout: 'main', candidate: 'candidate-1' })
  }

  expect(api.mock.calls.at(-1)?.[1]).toEqual({ revision: 8, search: 'one', path, layout: 'main', candidate: 'candidate-2' })
  expect(guest.loadURL).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: '确认正文步骤' })).toBeNull()
})

it.each(['redraw', 'revoked', 'navigate'] as const)('does not save a proposed layout on %s', async issue => {
  const { api, failure, update, change } = panel({ navigate: issue === 'navigate', revoked: issue === 'revoked' })
  const confirm = await screen.findByRole('button', { name: '确认正文步骤' })

  if (issue === 'redraw') {change()}
  fireEvent.click(confirm)
  await waitFor(() => expect(failure).toHaveBeenCalledOnce())
  expect(update).toHaveBeenCalledTimes(1)
  expect(api.mock.calls.map(([name]) => name)).not.toContain('article_adopt')
  expect(screen.queryByRole('button', { name: '确认正文步骤' })).toBeNull()
})
