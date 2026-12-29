import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentPreview } from './content-preview'
import { WritingFeedback } from './writing-references'

const item = {
  id: 'test-article',
  title: '春天的第一顿早饭',
  revision: 'r1',
  text_key: 't1',
  length: 65,
  scene: '日常记录'
}

const initial = {
  active: true,
  stamp: 'one',
  values: { scene: '自动判断' },
  articles: [item],
  feedback: {},
  score_options: [{ keep: 'natural', change: 'robotic', positive: '口吻自然', negative: '像 AI 写的' }],
  scores: {}
}

afterEach(cleanup)

it('在生成稿下评分，能看到上一轮提炼的写法，改分和撤销都不调用审核或发稿', async () => {
  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path.startsWith('/content/'))
      {return {
        content: {
          id: item.id,
          title: item.title,
          body: '早饭是春天的味道。',
          content_revision: 'r1',
          writing_skill: {
            scene: '日常记录',
            platform: 'xiaohongshu',
            rating_lesson: '第一句先说一个细节。',
            rating_count: 2
          }
        },
        training_application: {
          rules: [],
          candidates: [{ 写法: '用短句', 范围: '当前平台', 支持篇数: 2 }],
          feedback: [{ title: '早餐练习', score: 4, comments: ['开头直接说重点'] }],
          examples: [{ title: '早餐练习', score: 4, scene: '日常记录' }]
        },
        sources: [],
        assets: []
      }}

    const body = options?.body

    if (!body) {return initial}

    return {
      ...initial,
      stamp: 'two',
      scores: body.score ? { [item.id]: { score: body.score, tags: body.tags, note: body.note } } : {}
    }
  })

  const ctx = { rest } as unknown as PluginContext
  render(
    <MemoryRouter>
      <ContentPreview ctx={ctx} identity={item.id} publication={false} refresh={vi.fn()} />
    </MemoryRouter>
  )
  expect(await screen.findByText('第一句先说一个细节。')).toBeTruthy()
  fireEvent.click(screen.getByText('训练成果应用记录'))
  expect(screen.getByText('用短句')).toBeTruthy()
  expect(screen.getByText(/候选 · 弱参考 · 当前平台 · 2 篇支持/)).toBeTruthy()
  expect(screen.getByText('《早餐练习》4 星：开头直接说重点')).toBeTruthy()
  expect(screen.getByText('《早餐练习》 · 4 星训练稿')).toBeTruthy()
  fireEvent.click(await screen.findByRole('button', { name: '4 星，满意' }))
  fireEvent.click(screen.getByText('像 AI 写的'))
  fireEvent.click(screen.getByText('口吻自然'))
  expect(screen.getByText('像 AI 写的').getAttribute('aria-pressed')).toBe('false')
  fireEvent.change(screen.getByLabelText('评分评语'), { target: { value: '结尾收短一点' } })
  expect(rest.mock.calls.filter(([, options]) => options?.body)).toHaveLength(0)
  fireEvent.click(screen.getByText('保存评分'))
  expect(await screen.findByText(/评分已保存/)).toBeTruthy()
  expect(rest.mock.calls.at(-1)).toEqual([
    '/writing-preferences',
    expect.objectContaining({
      method: 'PUT',
      body: {
        action: 'score',
        single: true,
        stamp: 'one',
        platform: 'xiaohongshu',
        article: item.id,
        content_revision: 'r1',
        text_key: 't1',
        score: 4,
        tags: ['natural'],
        note: '结尾收短一点'
      }
    })
  ])
  fireEvent.click(screen.getByText('修改评分'))
  fireEvent.click(screen.getByRole('button', { name: '5 星，非常满意' }))
  fireEvent.click(screen.getByText('保存评分'))
  await waitFor(() => expect(screen.queryByLabelText('评分评语')).toBeNull())
  expect(rest.mock.calls.at(-1)?.[1]?.body).toMatchObject({ score: 5, stamp: 'two' })
  fireEvent.click(screen.getByText('修改评分'))
  fireEvent.click(screen.getByText('撤销评分'))
  expect(await screen.findByText(/已撤销评分/)).toBeTruthy()
  expect(rest.mock.calls.at(-1)?.[1]?.body?.score).toBeNull()
  expect(rest.mock.calls.filter(([, opt]) => opt?.body).every(([path]) => path === '/writing-preferences')).toBe(true)
})

it('评分失败保留已填写内容，显示冲突原因', async () => {
  const rest = vi
    .fn()
    .mockResolvedValueOnce(initial)
    .mockRejectedValueOnce(new Error('409: {"detail":"文章版本已变化"}'))

  render(<WritingFeedback article={item.id} ctx={{ rest } as unknown as PluginContext} generated revision="r1" />)
  fireEvent.click(await screen.findByRole('button', { name: '2 星，需要改进' }))
  fireEvent.change(screen.getByLabelText('评分评语'), { target: { value: '开头说得太长了' } })
  fireEvent.click(screen.getByText('保存评分'))
  expect((await screen.findByRole('alert')).textContent).toContain('文章版本已变化')
  expect(screen.getByDisplayValue('开头说得太长了')).toBeTruthy()
  expect(screen.queryByText(/评分已保存/)).toBeNull()
})
