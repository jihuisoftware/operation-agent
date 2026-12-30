import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { SectionPage } from './section-page'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'work' }) } } }
})
afterEach(cleanup)

it('可从内容作品筛选待核对分发，原记录仅允许只读核对', async () => {
  const request = vi.fn(async (path: string, options?: { body?: unknown }) => {
    if (options?.body) {
      return {}
    }

    const query = new URL(path, 'https://example.test').searchParams

    const row = {
      id: 'r1',
      content_id: 'article-2',
      revision: 3,
      site: 'weibo',
      name: '微博',
      title: '同一篇春茶',
      account_id: 'author',
      at: '2026-12-29T10:00:00Z',
      detail: '未确认公开作品',
      state: 'unknown'
    }

    const published = { ...row, id: 'r2', site: 'douyin', name: '抖音', state: 'published', detail: '作品已核对' }
    const items = query.get('status') === 'attention' ? [row] : [row, published]

    return {
      counts: { all: 2, pending: 0, attention: 1, published: 1, cancelled: 0 },
      items,
      total: items.length,
      page: 1,
      total_pages: 1,
      sites: [
        { site: 'weibo', name: '微博' },
        { site: 'douyin', name: '抖音' }
      ],
      can_manage: true
    }
  })

  render(
    <MemoryRouter initialEntries={['/content?tab=distribution&business_id=b&topic_id=t']}>
      <SectionPage ctx={{ rest: request } as unknown as PluginContext} section="content" />
    </MemoryRouter>
  )
  await screen.findByText(/作品已核对/)
  fireEvent.click(screen.getByRole('button', { name: /待处理.*1/ }))
  await waitFor(() => expect(screen.queryByText(/作品已核对/)).toBeNull())
  fireEvent.click(screen.getByRole('button', { name: '只读核对作品' }))
  await waitFor(() =>
    expect(request.mock.calls.filter(([, options]) => options?.body)).toEqual([
      [
        expect.stringContaining('/content/article-2/distribution'),
        expect.objectContaining({ body: { action: 'check', release: 'r1', revision: 3 } })
      ]
    ])
  )
  expect(screen.queryByRole('button', { name: '批准并立即分发' })).toBeNull()
})
