import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { TopicFeedback } from './topic-feedback'

afterEach(cleanup)

const peers = [
  { title: '访茶园', day: '2026-12-29', value: 0 },
  { title: '冲泡笔记', day: '2026-12-25', value: 9 },
  { title: '采茶日记', day: '2026-12-22', value: 4 }
]

const post = {
  title: '春茶', site_name: '抖音', day: '2026-12-30', key: 'work', direction: 'auto_likes',
  revision: 1, reference: 'shown', origin: { business_id: 'biz', topic_id: 'tea', site: 'douyin' }
}

it('shows the local baseline including zero and withdraws only the selected feedback', async () => {
  const comparison = { name: '点赞数', value: 9, median: 4, direction: 'extend', peers }

  const rest = vi.fn().mockResolvedValueOnce({ items: [{ ...post, comparison }] })
    .mockResolvedValueOnce({ items: [{ ...post, direction: '', revision: 2 }] })

  const changed = vi.fn()

  render(<TopicFeedback ctx={{ rest } as unknown as PluginContext} onChange={changed} supplied={{ shown: 1 }} />)
  fireEvent.click(screen.getByRole('button', { name: '根据已发布作品调整选题' }))
  expect(await screen.findByText(/本篇 9.*中位数 4.*继续深挖/)).toBeTruthy()
  expect(screen.getByText('本批选题已提供')).toBeTruthy()
  fireEvent.click(screen.getByText('查看对比依据 · 3 篇'))
  const rows = within(screen.getByRole('list', { name: '对比作品的 24 小时点赞数' })).getAllByRole('listitem')

  expect(rows.map(row => row.textContent)).toEqual(peers.map(p => p.day + p.title + p.value))
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '撤回反馈' }))
  await waitFor(() => expect(changed).toHaveBeenCalledOnce())
  expect(rest.mock.calls[1]).toEqual(['/topics/feedback', { method: 'POST', body: { key: 'work', revision: 1, direction: '' } }])
  expect(screen.queryByText('访茶园')).toBeNull()
})

it('explains incomplete baselines without inventing a median or claiming use', async () => {
  const comparison = { name: '点赞数', reason: '同类作品不足三篇', direction: '', peers: peers.slice(0, 2) }
  const rest = vi.fn().mockResolvedValue({ items: [{ ...post, reference: undefined, comparison }] })

  render(<TopicFeedback ctx={{ rest } as unknown as PluginContext} onChange={vi.fn()} supplied={{ shown: 1 }} />)
  fireEvent.click(screen.getByRole('button', { name: '根据已发布作品调整选题' }))
  expect(await screen.findByText(/同类作品不足三篇/)).toBeTruthy()
  expect(screen.getByText('查看对比依据 · 2 篇')).toBeTruthy()
  expect(screen.queryByText(/此前三篇中位数/)).toBeNull()
  expect(screen.queryByText('本批选题已提供')).toBeNull()
})
