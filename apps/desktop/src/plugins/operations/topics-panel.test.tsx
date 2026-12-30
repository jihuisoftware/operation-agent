import { host, type PluginContext } from '@hermes/plugin-sdk'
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

it('shows which post directions went into planning and withdraws without regenerating or changing a selection', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const origin = { business_id: 'biz', topic_id: 'kitchen', action_id: 'abc&tab=all' }

  const post = { key: 'opaque', title: '厨房抽屉分区', revision: 4, day: '2026-12-21', direction: 'extend', origin, metrics: [
    { name: '咨询', unit: '次', value: 0, definition: '去重', window_hours: 24, day: '2026-12-22' },
    { name: '收藏', unit: '次', value: null, definition: '净收藏', window_hours: 48, day: '2026-12-23', conflict: true }
  ] }

  let active = true

  const rest = vi.fn(async (path: string, options?: { method: string; body: unknown }) => {
    if (path === '/topics') {
      return { version: 1, day: '2026-12-23', scope_topic: '厨房', selected: { title: '确定的题目' }, candidates: [],
        feedback_versions: active ? { opaque: 4 } : {}, feedback_stale: !active }
    }

    if (path !== '/topics/feedback') { throw new Error('不应调用其他功能') }

    if (options?.method === 'POST') { active = false }

    return { items: [active ? post : { ...post, direction: '', revision: 5 }] }
  })

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '根据已发布作品调整选题' }))
  expect(await screen.findByText('本批选题已提供')).toBeTruthy()
  expect(screen.getByText('咨询 · 0次')).toBeTruthy()
  expect(screen.getByText('收藏 · 同一时刻读数冲突，待核对')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看原发布记录' }))
  expect(navigate).toHaveBeenCalledExactlyOnceWith('/content?tab=published&record=abc%26tab%3Dall&business_id=biz&topic_id=kitchen')
  navigate.mockRestore()
  expect(screen.getByRole('button', { name: '继续深挖' }).getAttribute('aria-pressed')).toBe('true')
  fireEvent.click(screen.getByRole('button', { name: '撤回反馈' }))
  expect(await screen.findByText(/已停用自动推荐/)).toBeTruthy()
  expect(screen.queryByText('本批选题已提供')).toBeNull()
  expect(screen.getByText('确定的题目')).toBeTruthy()
  expect(rest.mock.calls.filter(([, options]) => options?.method === 'POST')).toEqual([
    ['/topics/feedback', { method: 'POST', body: { key: 'opaque', revision: 4, direction: '' } }]
  ])
})

it('reloads a competing feedback change without replaying the rejected write', async () => {
  const post = { key: 'post', title: '厨房动线', revision: 0, day: '2026-12-21', direction: '',
    origin: { business_id: 'biz', topic_id: 'kitchen', action_id: 'abc' } }

  const rest = vi.fn(async (path: string, options?: { method: string }) => {
    if (path === '/topics') { return { day: '2026-12-23', scope_topic: '厨房', candidates: [] } }

    if (options?.method === 'POST') {
      post.revision += 1
      post.direction = 'avoid'
      throw new Error('反馈已在其他窗口修改')
    }

    return { items: [{ ...post }] }
  })

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '根据已发布作品调整选题' }))
  fireEvent.click(await screen.findByRole('button', { name: '换个角度' }))
  expect((await screen.findByRole('alert')).textContent).toContain('请先刷新作品')
  fireEvent.click(screen.getByRole('button', { name: '刷新作品' }))
  expect((await screen.findByRole('button', { name: '减少同类' })).getAttribute('aria-pressed')).toBe('true')
  expect(rest.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1)
})

it('按站点显示选题反馈，只在明确选择后采用同账号的 24 小时对比', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})

  const post = {
    key: 'site-ref', title: '春茶', day: '2026-12-27', revision: 0, direction: '', site_name: '抖音',
    origin: { business_id: 'biz', topic_id: 'tea', site: 'douyin' }
  }

  const writes: unknown[] = []

  const rest = vi.fn(async (path: string, options?: { method: string; body: unknown }) => {
    if (path === '/topics') {return { day: '2026-12-30', scope_topic: '茶', candidates: [] }}

    if (path !== '/topics/feedback') {throw Error('不应触发网页操作或选题生成')}

    if (options?.method === 'POST') {writes.push(options.body)}

    return { items: [writes.length ? { ...post, direction: 'auto_likes', revision: 1,
      comparison: { direction: 'extend', median: 4, value: 9, name: '点赞数' } } : post] }
  })

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '根据已发布作品调整选题' }))
  expect(await screen.findByText('抖音')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看分发记录' }))
  expect(navigate).toHaveBeenCalledWith('/content?tab=distribution&platform=douyin&business_id=biz&topic_id=tea')
  navigate.mockRestore()
  expect(writes).toHaveLength(0)
  fireEvent.click(screen.getByText('按 24 小时数据调整'))
  fireEvent.click(screen.getByRole('button', { name: '点赞数' }))
  expect(await screen.findByText(/本篇 9.*中位数 4.*继续深挖/)).toBeTruthy()
  expect(writes).toEqual([{ key: 'site-ref', revision: 0, direction: 'auto_likes' }])
})
