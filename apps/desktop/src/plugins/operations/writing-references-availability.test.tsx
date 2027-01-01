import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { WritingFeedback } from './writing-references'

afterEach(cleanup)

it('keeps both withdrawal controls when the article cannot contribute to writing', async () => {
  const item = { id: 'work', revision: 'rev', text_key: 'text', unavailable: '资料或配图授权已变化，暂不参与写作' }

  const page = {
    platform: 'zhihu', active: true, articles: [item], feedback: { work: { rating: 'reference' } },
    scores: { work: { score: 5, tags: [], note: '' } }, score_options: [], stamp: 'original', values: {}
  }

  const rest = vi.fn().mockResolvedValueOnce(page)
    .mockResolvedValueOnce({ ...page, feedback: {}, stamp: 'after' })
    .mockResolvedValueOnce({ ...page, feedback: {}, scores: {}, stamp: 'done' })

  const ctx = { rest } as unknown as PluginContext

  render(<WritingFeedback article="work" ctx={ctx} generated platform="zhihu" revision="rev" />)
  expect(await screen.findByText(item.unavailable)).toBeTruthy()
  expect(screen.queryByRole('group', { name: '给文章打分' })).toBeNull()
  expect(screen.queryByText('喜欢这种写法')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '移除范文' }))
  await waitFor(() => expect(screen.queryByText('移除范文')).toBeNull())
  expect(rest.mock.calls[1][1].body).toMatchObject({ action: 'feedback', article: 'work', rating: 'remove' })
  fireEvent.click(screen.getByRole('button', { name: /撤销评分/ }))
  await waitFor(() => expect(screen.queryByRole('button', { name: /撤销评分/ })).toBeNull())
  expect(rest.mock.calls[2][1].body).toMatchObject({ action: 'score', score: null, stamp: 'after', content_revision: 'rev' })
})
