import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { TopicsPanel } from './topics-panel'

afterEach(cleanup)

it('persists a manual topic without starting generation or publication', async () => {
  const data = { version: 7, day: '2026-11-01', scope_topic: '收纳', brief_id: 'brief-1', candidates: [], selected: null as any }

  const rest = vi.fn(async (path: string, options?: any) => {
    if (path === '/topics/select') {
      data.selected = { title: options.body.title, origin: 'manual', source_ids: [], reason: '用户指定' }

      return data.selected
    }

    return { ...data }
  })

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.change(await screen.findByLabelText('手动指定选题'), { target: { value: '300 元厨房收纳改造' } })
  fireEvent.click(screen.getByRole('button', { name: '使用这个选题' }))
  expect(await screen.findByText('用户已指定')).toBeTruthy()
  expect(screen.getByText('300 元厨房收纳改造')).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/topics/select', { method: 'POST', body: { title: '300 元厨房收纳改造', version: 7 } })
  expect(rest.mock.calls.every(([path]) => ['/topics', '/topics/select'].includes(path))).toBe(true)
})

it('selects a candidate by its saved batch and shows a rejected stale selection', async () => {
  const data = { version: 2, day: '2026-11-01', scope_topic: '收纳', brief_id: 'b1',
    candidates: [{ title: '收纳步骤', reason: '实测资料', source_ids: ['s1'] }], selected: null }

  const rest = vi.fn(async (path: string) => {
    if (path === '/topics/select') { throw new Error('候选选题已变化') }

    return data
  })

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '选用' }))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('候选选题已变化'))
  expect(rest).toHaveBeenCalledWith('/topics/select', { method: 'POST', body: { candidate_index: 0, brief_id: 'b1', version: 2 } })
  expect(screen.queryByText('用户已指定')).toBeNull()
})

it('only forces a new model result from the explicit regenerate button', async () => {
  const data = { version: 7, day: '2026-11-04', scope_topic: '收纳', brief_id: null, candidates: [], selected: null }

  const rest = vi.fn(async (path: string) => path === '/topics/generate'
    ? { state: 'completed', detail: '选题已保存' } : data)

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '生成选题（优先复用）' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/topics/generate', expect.objectContaining({
    body: { version: 7, request_id: expect.any(String), force: false }
  })))
  const regenerate = screen.getByRole('button', { name: '重新生成选题' })
  await waitFor(() => expect((regenerate as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(regenerate)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/topics/generate', expect.objectContaining({
    body: { version: 7, request_id: expect.any(String), force: true }
  })))
})

it('explains each recommendation score and distinguishes a zero from missing ratings', async () => {
  const data = {
    version: 1, day: '2026-12-23', scope_topic: '收纳', brief_id: 'b1', selected: null,
    score_dimensions: [
      { key: 'pain', label: '用户痛点', max: 25 }, { key: 'fit', label: '目标契合度', max: 25 },
      { key: 'novelty', label: '差异化', max: 20 }, { key: 'discovery', label: '流量潜力', max: 15 },
      { key: 'sharing', label: '传播价值', max: 15 }
    ],
    candidates: [
      { title: '如何整理抽屉', reason: '找物费时', source_ids: ['s1'], score: 87,
        scores: { pain: 22, fit: 24, novelty: 18, discovery: 10, sharing: 13 } },
      { title: '收纳旧物', source_ids: ['s2'], score: 0,
        scores: { pain: 0, fit: 0, novelty: 0, discovery: 0, sharing: 0 } },
      { title: '整理厨房', source_ids: ['s3'] }
    ]
  }

  const rest = vi.fn(async () => data)
  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  const summary = await screen.findByText('推荐分 87 / 100')
  fireEvent.click(summary)
  expect(summary.closest('details')?.open).toBe(true)
  expect(screen.getByText('用户痛点 22 / 25')).toBeTruthy()
  expect(screen.getByText('推荐分 0 / 100')).toBeTruthy()
  expect(screen.getAllByText('暂无完整评分')).toHaveLength(1)
})
