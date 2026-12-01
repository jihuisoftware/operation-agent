import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { SourceLibrary } from './source-library'
import { SourceDetail } from './source-detail'

afterEach(cleanup)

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
