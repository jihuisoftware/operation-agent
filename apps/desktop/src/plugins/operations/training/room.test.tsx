import type { PluginContext, PluginStorage } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { SectionPage } from '../section-page'

import { WritingTraining } from './room'

afterEach(cleanup)

function setup() {
  const cache = new Map<string, unknown>()

  const storage: PluginStorage = {
    get: <T,>(k: string, d: T) => (cache.has(k) ? (cache.get(k) as T) : d),
    set: (k, v) => cache.set(k, v),
    remove: k => cache.delete(k)
  }

  const row = { id: 'one', title: '旧文', body: '一段原文。', kind: 'AI', parent: '', at: new Date().toISOString() }
  const step = { id: 's', scene: '日常记录', seed: '早餐', mode: '自由试写', versions: [row], links: {} }

  const data = {
    active: true,
    platform: 'xiaohongshu',
    platforms: { xiaohongshu: '小红书' },
    scope: 'scope',
    stamp: 'initial',
    sessions: [],
    scenes: ['自动判断', '日常记录'],
    tags: [],
    dimensions: ['标题', '开头'],
    rules: [],
    stats: { count: 0, first_count: 0, problems: [] },
    sources: [],
    images: [],
    topics: [],
    works: [{ id: 'example', title: '旧文', revision: 'content-1', scene: '日常记录' }]
  }

  const requests: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, opts?: { body: Record<string, unknown> }) => {
    const body = opts?.body

    if (!body) {
      return data
    }

    requests.push(body)

    if (body.action === 'rewrite') {
      const review = { score: body.score, learned: true, note: body.note, summary: '把细节放在开头', scope: '当前平台' }

      return {
        ...data,
        stamp: 'new',
        selected: 'two',
        sessions: [
          {
            ...step,
            versions: [
              { ...row, review },
              { ...row, id: 'two', parent: row.id, title: '新文', body: '早餐的香味。' }
            ]
          }
        ]
      }
    }

    if (body.action === 'import' || body.action === 'generate' || body.action === 'paste') {
      return { ...data, stamp: 'next', selected: 'one', sessions: [step] }
    }

    throw Error('unexpected ' + path)
  })

  return { ctx: { rest, storage } as unknown as PluginContext, requests, rest }
}

it('从内容作品新建、评分、划选批注并改写，新版能对比原稿', async () => {
  const { ctx, requests, rest } = setup()
  render(
    <MemoryRouter initialEntries={['/content?tab=training']}>
      <SectionPage ctx={ctx} section="content" />
    </MemoryRouter>
  )
  const seed = await screen.findByLabelText('试写要求', {}, { timeout: 10000 })
  fireEvent.change(seed, { target: { value: '早餐' } })
  fireEvent.click(screen.getByRole('button', { name: '开始试写' }))
  const text = await screen.findByLabelText<HTMLTextAreaElement>('训练稿正文')
  text.focus()
  text.setSelectionRange(0, 2)
  fireEvent.select(text)
  fireEvent.change(screen.getByLabelText('批注意见'), { target: { value: '太笼统' } })
  fireEvent.click(screen.getByRole('button', { name: '添加批注' }))
  fireEvent.click(screen.getByLabelText('整体评分3 星'))
  fireEvent.change(screen.getByLabelText('批改意见'), { target: { value: '起笔直接些' } })
  fireEvent.click(screen.getByLabelText(/记为明确要求/))
  fireEvent.click(screen.getByRole('button', { name: '提交批改' }))
  await screen.findByText('把细节放在开头')
  expect(requests[1]).toMatchObject({
    version_id: 'one',
    score: 3,
    explicit: true,
    stamp: 'next',
    action: 'rewrite',
    annotations: [{ start: 0, end: 2, quote: '一段', note: '太笼统' }]
  })
  expect(screen.queryByText('删除这次训练')).toBeNull()
  fireEvent.keyDown(screen.getByRole('button', { name: '更多操作' }), { key: 'ArrowDown' })
  await screen.findByRole('menuitem', { name: '收藏本版' })
  fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
  fireEvent.click(screen.getByRole('button', { name: '版本对比' }))
  expect(screen.getByText('当前稿 · 新段落')).toBeTruthy()
  expect(rest.mock.calls.every(([path]) => path.startsWith('/writing-training'))).toBe(true)
})

it('加入已有文章时先显示副本说明，确认才提交原稿指纹', async () => {
  const { ctx, requests } = setup()
  render(<WritingTraining ctx={ctx} initialArticle="example" initialPlatform="xiaohongshu" />)
  const button = await screen.findByText('导入训练副本')
  expect(requests).toHaveLength(0)
  fireEvent.click(button)
  await screen.findByLabelText('训练稿正文')
  expect(requests[0]).toMatchObject({ action: 'import', article: 'example', content_revision: 'content-1' })
  fireEvent.click(screen.getByText('直接编辑'))
  fireEvent.change(screen.getByLabelText('训练稿正文'), { target: { value: '我来试试' } })
  expect(screen.queryByRole('button', { name: '送去审核' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '放弃手改' }))
  fireEvent.click(screen.getByRole('button', { name: '送去审核' }))
  expect(screen.getByRole<HTMLButtonElement>('button', { name: '确认提交待审核' }).disabled).toBe(true)
  expect(requests).toHaveLength(1)
})

it('选中文字不影响打星提交，未写内容的批注不会进入请求', async () => {
  const { ctx, requests } = setup()
  render(<WritingTraining ctx={ctx} initialArticle="example" initialPlatform="xiaohongshu" />)
  fireEvent.click(await screen.findByText('导入训练副本'))
  const text = await screen.findByLabelText<HTMLTextAreaElement>('训练稿正文')
  expect(screen.queryByText('训练统计')).toBeNull()
  expect(screen.queryByLabelText('下一篇选题')).toBeNull()
  expect(screen.queryByLabelText('切换文章版本')).toBeNull()
  fireEvent.click(screen.getByLabelText('整体评分3 星'))
  text.focus()
  text.setSelectionRange(0, 2)
  fireEvent.select(text)
  expect(screen.getByLabelText('批注意见')).toBeTruthy()
  const submit = screen.getByRole<HTMLButtonElement>('button', { name: '提交批改' })
  expect(submit.disabled).toBe(false)
  fireEvent.click(submit)
  await screen.findByText('把细节放在开头')
  expect(requests[1]).toMatchObject({ action: 'rewrite', annotations: [], score: 3 })
})

it('按需显示下一篇选题，输入的批注可随意见提交，切换记录不丢内容', async () => {
  const { ctx, requests } = setup()
  render(<WritingTraining ctx={ctx} initialArticle="example" initialPlatform="xiaohongshu" />)
  fireEvent.click(await screen.findByText('导入训练副本'))
  const text = await screen.findByLabelText<HTMLTextAreaElement>('训练稿正文')
  text.focus()
  text.setSelectionRange(0, 2)
  fireEvent.select(text)
  fireEvent.change(screen.getByLabelText('批注意见'), { target: { value: '开头换成一个问题' } })
  fireEvent.click(screen.getByLabelText('整体评分4 星'))
  fireEvent.change(screen.getByLabelText('提交后的操作'), { target: { value: 'next' } })
  fireEvent.change(screen.getByLabelText('下一篇选题'), { target: { value: '晚饭' } })
  fireEvent.click(screen.getByText('学习记录'))
  expect(screen.getByText('训练统计')).toBeTruthy()
  fireEvent.click(screen.getByText('返回训练'))
  expect(screen.getByDisplayValue('晚饭')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('提交后的操作'), { target: { value: 'rewrite' } })
  fireEvent.click(screen.getByRole('button', { name: '提交批改' }))
  await screen.findByText('把细节放在开头')
  expect(requests[1]).toMatchObject({
    action: 'rewrite',
    score: 4,
    seed: '',
    annotations: [{ quote: '一段', note: '开头换成一个问题' }]
  })
})
