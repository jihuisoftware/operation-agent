import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ArticleLessonPanel } from './article-lesson'
import * as reader from './article-reader'
import type { ArticleResponse } from './article-reader'
import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'

const origin = 'https://news.example'

const current: ArticleResponse = {
  session: 'session', revision: 5,
  article: { protocol: 1, rule: { route: 'post', layout: 'article' }, passes: 2, supports_save_receipt: true }
}

const item = { path: '/post/tea', title: '手冲指南', text: '先准备滤杯和滤纸，再记录每一次冲泡使用的水温和研磨粗细。', preview: 'once' }
const recent = { search: 'recent', ids: ['post_tea'] }
const saved = { ...current, source_id: 'a'.repeat(64) }

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

async function setup(response: 'lost' | 'ok' | 'mismatch' | 'legacy' | 'navigate' | 'stale' | 'incomplete' | 'late') {
  const state = response === 'legacy'
    ? { ...current, article: { ...current.article!, supports_save_receipt: undefined } }
    : current

  const guest = Object.assign(new EventTarget(), {
    getURL: () => origin + item.path, executeJavaScript: vi.fn(), loadURL: vi.fn()
  }) as unknown as Guest

  const update = vi.fn()
  const failure = vi.fn()
  const inspect = vi.spyOn(reader, 'inspectArticle').mockResolvedValue({ result: state, candidate: undefined, preview: item })

  const task = (run: (page: LessonPage) => Promise<void>) =>
    run({ origin, guest, site: 'manual-test', assertCurrent: vi.fn() }).catch(failure)

  const api = vi.fn(async (action: string, fields: Record<string, unknown>) => {
    if (action === 'article_save') {
      if (response === 'ok') {return saved}

      if (response === 'incomplete') {return { ...saved, source_id: 'invalid' }}

      if (response === 'navigate') {guest.dispatchEvent(new Event('did-start-navigation'))}
      throw new Error('连接中断')
    }

    if (action !== 'article_receipt') {throw new Error('意外操作')}

    if (response === 'late') {guest.dispatchEvent(new Event('did-navigate-in-page'))}

    if (response === 'stale') {return { ...saved, session: 'other', saved_digest: String(fields.digest) }}

    return { ...saved, saved_digest: response === 'mismatch' ? 'other' : String(fields.digest) }
  })

  render(<ArticleLessonPanel api={api} busy={false} current={state} guest={guest}
    recent={recent} task={task} topic="茶" update={update} />)
  fireEvent.click(screen.getByText('仅预览当前正文'))
  fireEvent.click(await screen.findByRole('button', { name: '确认公开并加入资料库' }))
  await waitFor(() => expect(failure.mock.calls.length + update.mock.calls.length).toBe(2))
  expect(screen.queryByRole('button', { name: '确认公开并加入资料库' })).toBeNull()
  expect(inspect).toHaveBeenCalledTimes(1)
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  expect(guest.loadURL).not.toHaveBeenCalled()
  expect(api.mock.calls.filter(([name]) => name === 'article_save')).toHaveLength(1)

  return { api, update, failure }
}

it.each(['lost', 'incomplete'] as const)('confirms a %s response once without resending the article', async issue => {
  const { api, update, failure } = await setup(issue)

  expect(api.mock.calls).toEqual([
    ['article_save', { ...item, revision: 5, search: 'recent' }],
    ['article_receipt', { revision: 5, search: 'recent', preview: 'once', digest: expect.stringMatching(/^[a-f0-9]{64}$/) }]
  ])
  expect(failure).not.toHaveBeenCalled()
  expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ source_id: saved.source_id }), expect.stringContaining('未重复保存'))
})

it('a successful first response does not request another check', async () => {
  const { api, update } = await setup('ok')

  expect(api).toHaveBeenCalledTimes(1)
  expect(update).toHaveBeenLastCalledWith(saved, '已保存到当前主题的资料库。')
})

it.each(['navigate', 'legacy', 'mismatch', 'stale', 'late'] as const)('never claims a save after %s', async issue => {
  const { api, update, failure } = await setup(issue)

  expect(failure).toHaveBeenCalledTimes(1)
  expect(update).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenCalledTimes(['navigate', 'legacy'].includes(issue) ? 1 : 2)

  if (issue === 'legacy' || issue === 'mismatch') {expect(failure.mock.calls[0][0].message).toContain('资料库核对')}
})
