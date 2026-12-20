import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { PhoneArticleLinks } from './phone-article-links'
import { SourceDetail } from './source-detail'
import { SourceLibrary } from './source-library'

afterEach(cleanup)

it('keeps expired article cleanup tied to the reviewed list and supports cancellation', async () => {
  const items = ['expired', 'waiting', 'expired', 'linked'].map((state, i) => ({
    id: 'share-' + i, state, name: '书库', received: '2026-12-19T01:00:00Z'
  }))

  const rest = vi.fn().mockResolvedValueOnce({ items, expired_snapshot: 'review-1' })
    .mockResolvedValueOnce({ withdrawn: 2 }).mockResolvedValue({ items: [items[1], items[3]] })

  const refresh = vi.fn()

  render(<PhoneArticleLinks ctx={{ rest } as unknown as PluginContext} info={{ account: 'a', epoch: 1, count: 4 }}
    refresh={refresh} select={vi.fn()} />)
  fireEvent.click(screen.getByText('手机文章线索 · 4 条'))
  const cleanupButton = await screen.findByRole('button', { name: '清理 2 条过期线索' })
  fireEvent.click(cleanupButton)
  fireEvent.click(await screen.findByRole('button', { name: '取消' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(rest).toHaveBeenCalledOnce()
  fireEvent.click(cleanupButton)
  fireEvent.click(await screen.findByRole('button', { name: '确认清理' }))
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce())
  expect(rest).toHaveBeenNthCalledWith(2, '/workspaces/phone-articles', {
    method: 'POST', body: { action: 'withdraw_expired', account: 'a', epoch: 1, snapshot: 'review-1' }
  })
  await screen.findByText(/等待从网页确认保存原文/)
  expect(screen.queryByRole('button', { name: /清理/ })).toBeNull()
})

it('keeps simultaneous shares distinguishable and withdraws only the numbered phone selected', async () => {
  const items = [2, 1].map(phone => ({ phone, sequence: phone + 6, id: 'event-' + phone, name: '书库',
    received: '2026-12-20T04:00:00Z', state: 'linked', source_id: 'public', route: 'ja/post' }))

  const rest = vi.fn(async (_path: string, options: { body: { action: string } }) =>
    options.body.action === 'list' ? { items } : { state: 'withdrawn' })

  const refresh = vi.fn()
  render(<PhoneArticleLinks ctx={{ rest } as unknown as PluginContext} info={{ account: 'a', epoch: 1, count: 2 }}
    refresh={refresh} select={vi.fn()} />)
  fireEvent.click(screen.getByText('手机文章线索 · 2 条'))
  const chosen = await screen.findByRole('button', { name: /撤回.*手机 2 · 线索 8/ })
  expect(screen.getByRole('button', { name: /撤回.*手机 1 · 线索 7/ })).toBeTruthy()
  fireEvent.click(chosen)
  const dialog = await screen.findByRole('dialog', { name: '撤回手机文章线索？' })
  expect(dialog.textContent).toContain('手机 2 · 线索 8')
  expect(dialog.textContent).toContain('/ja/post/')
  expect(dialog.textContent).not.toContain('手机 1')
  expect(rest).toHaveBeenCalledOnce()
  fireEvent.click(within(dialog).getByRole('button', { name: '确认撤回' }))
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce())
  expect(rest).toHaveBeenCalledWith('/workspaces/phone-articles', {
    method: 'POST', body: { action: 'withdraw', id: 'event-2', account: 'a', epoch: 1 }
  })
})

it('shows mobile references separately and withdraws only the confirmed record', async () => {
  const rest = vi.fn(async (path: string, options?: { body?: { action: string } }) => {
    if (path === '/workspaces/phone-articles') {
      if (options?.body?.action === 'withdraw') { return {state: 'withdrawn'} }

      return { items: [{id: 'pending', name: '书库', state: 'waiting', received: '2026-12-19T01:00:00Z'}] }
    }

    return { items: [], topic: '咖啡', total: 0, selected_count: 0, page: 1, total_pages: 1,
      phone_articles: { account: 'a', epoch: 4, count: 1 } }
  })

  render(<SourceLibrary ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText('手机文章线索 · 1 条'))
  await screen.findByText(/等待从网页确认保存原文/)
  expect(screen.queryByText('查看匹配资料')).toBeNull()
  fireEvent.click(screen.getByRole('button', {name: '撤回线索'}))
  expect(rest.mock.calls.some(([, options]) => options?.body?.action === 'withdraw')).toBe(false)
  fireEvent.click(await screen.findByRole('button', {name: '确认撤回'}))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/workspaces/phone-articles', {
    method: 'POST', body: { action: 'withdraw', id: 'pending', account: 'a', epoch: 4 }
  }))
})

it('shows recorded source metadata without placeholders or stray separators', async () => {
  const rest = vi.fn(async () => ({
    title: '来源详情', text: '正文片段', url: 'https://example.org/a',
    author: '  ', published_at: null, collected_at: '2026-11-23T01:19:47Z',
    document_language: 'zh', origins: [{ type: 'search', query: '小户型收纳' }],
    truncated: true, original_chars: 5000, images: [{ state: 'link_only', url: 'https://example.org/image' }]
  }))

  render(<SourceDetail ctx={{ rest } as unknown as PluginContext} identity="s1" onClose={vi.fn()} />)
  await screen.findByText('正文片段')
  expect(screen.getByText(/^采集时间：[^·]+$/)).toBeTruthy()
  expect(screen.queryByText(/作者：|发布时间：/)).toBeNull()
  expect(screen.getByText('正文语言：中文')).toBeTruthy()
  expect(screen.getByText('检索 · 小户型收纳')).toBeTruthy()
  expect(screen.getByText(/正文已截取/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: /复制原图链接/ })).toBeNull()
  expect(screen.getByText(/此来源没有采集到图片/)).toBeTruthy()
})

it('shows the article excerpt and topic on each card, with attribution only when supplied', async () => {
  const base = { state: 'read', scope_topic: '小户型收纳', excerpt: '来自原文的段落', summary: '整理摘要' }
  const items = [{ ...base, id: 'a', title: '玄关整理', author: '  ' }, { ...base, id: 'b', title: '厨房整理', author: '李明' }]
  const rest = vi.fn(async () => ({ items, topic: '收纳', total: 2, selected_count: 0, page: 1, total_pages: 1 }))
  render(<SourceLibrary ctx={{ rest } as unknown as PluginContext} />)
  const [anonymous, attributed] = (await screen.findAllByRole('article')).map(card => within(card))
  expect(anonymous.getByText('来自原文的段落')).toBeTruthy()
  expect(anonymous.getByText('小户型收纳')).toBeTruthy()
  expect(anonymous.queryByText(/作者/)).toBeNull()
  expect(attributed.getByText('李明')).toBeTruthy()
})

it('jumps directly to the last, first and entered page and resets search to page one', async () => {
  const rest = vi.fn(async (path: string) => {
    const params = new URL(path, 'http://localhost').searchParams

    return { version: 1, topic: '测试', total: 73, selected_count: 0, items: [],
      page: Number(params.get('page') || 1), total_pages: 4 }
  })

  render(<SourceLibrary ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText('第 1 页 / 共 4 页')).toBeTruthy()
  expect((screen.getByRole('button', { name: '首页' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '末页' }))
  expect(await screen.findByText('第 4 页 / 共 4 页')).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/sources?q=&page=4')
  expect((screen.getByRole('button', { name: '下一页' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '首页' }))
  await screen.findByText('第 1 页 / 共 4 页')
  fireEvent.change(screen.getByRole('spinbutton', { name: '跳转页码' }), { target: { value: '5' } })
  expect((screen.getByRole('button', { name: '跳转' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.change(screen.getByRole('spinbutton', { name: '跳转页码' }), { target: { value: '3' } })
  fireEvent.submit(screen.getByRole('button', { name: '跳转' }).closest('form')!)
  expect(await screen.findByText('第 3 页 / 共 4 页')).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/sources?q=&page=3')
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '收纳' } })
  fireEvent.click(screen.getByRole('button', { name: '搜索' }))
  await screen.findByText('第 1 页 / 共 4 页')
  expect(rest).toHaveBeenCalledWith('/sources?q=%E6%94%B6%E7%BA%B3&page=1')
})

it('shows saved picture/text material and pins historical evidence without publishing', async () => {
  const source = { id: 's1', title: '厨房整理资料', url: 'https://example.org/a', state: 'read', excerpt: '收纳摘要', text: '完整原始正文', images: [{ id: 'image', url: 'https://example.org/image', state: 'saved' }], selected: false }

  const rest = vi.fn(async (path: string, options?: any) => {
    if (path === '/sources/s1/reuse') { source.selected = options.body.enabled;

 return {} }

    if (path === '/sources/s1') { return { ...source, content_versions: [{ id: 'c', title: '内容版本一', day: '2026-11-01' }] } }

    if (path === '/sources/images/image') { return { mime: 'image/png', data: 'abc' } }

    return { version: 9, topic: '收纳', total: 1, selected_count: Number(source.selected), items: [{ ...source }], page: 1, total_pages: 1 }
  })

  render(<SourceLibrary ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText('厨房整理资料')).toBeTruthy()
  expect(await screen.findByAltText('采集来源的参考图片')).toBeTruthy()
  expect(screen.getByAltText('采集来源的参考图片').getAttribute('src')).toBe('data:image/png;base64,abc')
  fireEvent.click(screen.getByRole('button', { name: '加入长期素材' }))
  expect(await screen.findByRole('button', { name: '取消长期复用' })).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/sources/s1/reuse', { method: 'POST', body: { version: 9, enabled: true } })
  fireEvent.click(screen.getByRole('button', { name: '查看图文' }))
  expect(await screen.findByText('完整原始正文')).toBeTruthy()
  expect(screen.queryByText(/作者：|发布时间：|采集时间：|正文语言：|发现依据：/)).toBeNull()
  expect(screen.queryByText('参考图片 · 尚未授权公开发布')).toBeNull()
  expect(screen.queryByRole('button', { name: /查看全部图片/ })).toBeNull()
  expect(screen.getByText('内容版本一 · 2026-11-01')).toBeTruthy()
  expect(rest.mock.calls.every(([path]) => path.startsWith('/sources'))).toBe(true)
})

it('searches and pages through historical sources while showing retrieval failures', async () => {
  const rest = vi.fn(async (path: string) => ({ version: 1, topic: '测试', total: 25, selected_count: 0,
    items: [{ id: 'bad', title: '失败来源', url: 'https://example.org', state: 'unavailable', error: '正文读取失败' }], page: Number(new URL(path, 'http://localhost').searchParams.get('page') || 1), total_pages: 2 }))

  render(<SourceLibrary ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText('正文读取失败')).toBeTruthy()
  expect((screen.getByRole('button', { name: '加入长期素材' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '下一页' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/sources?q=&page=2'))
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '收纳' } })
  fireEvent.click(screen.getByRole('button', { name: '搜索' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/sources?q=%E6%94%B6%E7%BA%B3&page=1'))
})


it('folds the source gallery to two rows as its width changes', async () => {
  let resizeGallery: ((width: number) => void) | undefined

  class GalleryObserver {
    constructor(private callback: ResizeObserverCallback) {}
    observe(target: Element) {
      if (target.getAttribute('aria-label') === '资料图片') {
        resizeGallery = width => this.callback(
          [{ target, contentRect: { width } } as ResizeObserverEntry], this as unknown as ResizeObserver
        )
      }
    }
    disconnect() {}
    unobserve() {}
  }
  vi.stubGlobal('ResizeObserver', GalleryObserver)

  try {
    const images = Array.from({ length: 8 }, (_, index) => ({ id: String(index), state: 'saved' }))

    const rest = vi.fn(async (path: string) => path.startsWith('/sources/images/')
      ? { mime: 'image/png', data: 'abc' }
      : { id: 's', title: '图片资料', url: 'https://example.org', text: '正文', images })

    render(<SourceDetail ctx={{ rest } as unknown as PluginContext} identity="s" onClose={vi.fn()} />)
    const gallery = within(await screen.findByRole('list', { name: '资料图片' }))
    expect(resizeGallery).toBeDefined()
    act(() => resizeGallery!(650))
    expect(gallery.getAllByRole('listitem')).toHaveLength(6)
    fireEvent.click(screen.getByRole('button', { name: '查看全部图片（共 8 张）' }))
    expect(gallery.getAllByRole('listitem')).toHaveLength(8)
    act(() => resizeGallery!(320))
    fireEvent.click(screen.getByRole('button', { name: '收起图片' }))
    expect(gallery.getAllByRole('listitem')).toHaveLength(2)
    act(() => resizeGallery!(900))
    expect(gallery.getAllByRole('listitem')).toHaveLength(8)
    expect(screen.queryByRole('button', { name: /查看全部图片|收起图片/ })).toBeNull()
  } finally {
    vi.unstubAllGlobals()
  }
})

it('labels a confirmed manual article without displaying the lesson, ticket or account', async () => {
  const rest = vi.fn(async () => ({
    title: '手冲指南', url: 'https://public.example/post/coffee', text: '温杯',
    phone_links: { devices: 1, shares: 2, latest: '2026-12-19T02:00:00Z' },
    origins: [{ type: 'manual_article', version: 2, query: 'private-word', ticket: 'private-token' }],
    web_observations: { windows: 1, searches: 1, reads: 1, recent: [] }
  }))

  render(<SourceDetail ctx={{ rest } as unknown as PluginContext} identity="source" onClose={vi.fn()} />)
  await screen.findByText('手动确认的公开正文 · 规则版本 2')
  expect(screen.getByText(/手机分享同一网址 2 次 · 1 个设备标识/)).toBeTruthy()
  expect(screen.getByText('1 个网页窗口 · 搜索发现 1 次 · 读取正文 1 次')).toBeTruthy()
  expect(screen.queryByText(/private-/)).toBeNull()
})

it('distinguishes a listing sighting from a saved body across two windows', async () => {
  const rest = vi.fn(async () => ({
    title: '手冲记录', url: 'https://www.xiaohongshu.com/explore/' + 'a'.repeat(24),
    text: '第一杯', origins: [{ type: 'kanban', task_id: 'private-card' }],
    web_observations: {
      windows: 2, searches: 2, reads: 1,
      recent: [
        { operation: 'search', window: 2, received_at: '2026-12-19T09:30:00Z' },
        { operation: 'read', window: 1, received_at: '2026-12-19T09:20:00Z' },
        { operation: 'search', window: 1, received_at: '2026-12-19T09:10:00Z' }
      ]
    }
  }))

  render(<SourceDetail ctx={{ rest } as unknown as PluginContext} identity="note" onClose={vi.fn()} />)
  const summary = await screen.findByText('2 个网页窗口 · 搜索发现 2 次 · 读取正文 1 次')
  expect(screen.getByText('看板采集')).toBeTruthy()
  fireEvent.click(summary)
  const rows = within(screen.getByRole('list', { name: '最近采集记录' })).getAllByRole('listitem')
  expect(rows.map(row => row.textContent?.split(' · ').slice(0, 2))).toEqual([
    ['窗口 2', '搜索发现'], ['窗口 1', '读取正文'], ['窗口 1', '搜索发现']
  ])
  expect(screen.queryByText(/private-card/)).toBeNull()
})

it('hides the last topic’s observation history while loading the same note in another scope', async () => {
  const origin = { rest: async () => ({
    title: '主题甲', text: '甲的正文', url: 'https://example.org/note',
    web_observations: { windows: 1, searches: 0, reads: 1, recent: [] }
  }) } as unknown as PluginContext

  const onClose = vi.fn()
  const { rerender } = render(<SourceDetail ctx={origin} identity="note" onClose={onClose} />)
  await screen.findByText('1 个网页窗口 · 读取正文 1 次')
  let reject!: (error: Error) => void
  const destination = { rest: () => new Promise((_, fail) => { reject = fail }) } as unknown as PluginContext
  rerender(<SourceDetail ctx={destination} identity="note" onClose={onClose} />)
  expect(screen.queryByText(/个网页窗口|甲的正文/)).toBeNull()
  await act(async () => { reject(new Error('来源不存在')) })
  expect(screen.getByRole('alert').textContent).toContain('来源不存在')
  expect(screen.queryByText('甲的正文')).toBeNull()
})
