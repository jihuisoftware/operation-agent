import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { OrganizedLibrary } from './organized-library'

afterEach(cleanup)

function data(title: string) {
  return { topic: '收纳', total: 2, organized: 1, usable: 1, pending: 1, matching: 1, categories: { 方法教程: 1 }, next_cursor: null,
    items: [{ id: 'organized:1', source_id: 's1', title, url: 'https://example.org/source', category: '方法教程', summary: '整理后的摘要', relevant: true,
      facts: ['原文描述的方法'], opinions: ['作者认为更方便'], uncertainties: ['效果未独立验证'], keywords: ['厨房'], source_day: '2026-11-01', created: '2026-11-01T01:10:00Z' }] }
}

it('shows classified evidence and filters without starting work or external actions', async () => {
  const rest = vi.fn(async (_path: string) => data('厨房资料'))
  render(<OrganizedLibrary ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText('厨房资料')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '方法教程 · 1' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/organized-sources?q=&category=%E6%96%B9%E6%B3%95%E6%95%99%E7%A8%8B&cursor=0'))
  fireEvent.change(await screen.findByRole('searchbox'), { target: { value: '厨房' } })
  fireEvent.click(screen.getByRole('button', { name: '搜索' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/organized-sources?q=%E5%8E%A8%E6%88%BF&category=%E6%96%B9%E6%B3%95%E6%95%99%E7%A8%8B&cursor=0'))
  expect(rest.mock.calls.every(call => call.length === 1)).toBe(true)
})

it('opens the selected material and returns focus after either dismissal', async () => {
  const catalog = data('厨房资料')
  const second = { ...catalog.items[0], id: 'organized:2', title: '客厅资料', summary: '客厅收纳摘要', url: 'https://example.org/living-room' }
  catalog.items.push(second)
  render(<OrganizedLibrary ctx={{ rest: async () => catalog } as unknown as PluginContext} />)
  const card = (await screen.findByRole('heading', { name: second.title })).closest('article')!
  const trigger = within(card).getByRole('button', { name: '查看整理详情与来源' })
  expect(within(card).getByText(second.summary)).toBeTruthy()
  expect(screen.queryByText(second.opinions[0])).toBeNull()

  fireEvent.click(trigger)
  const dialog = await screen.findByRole('dialog', { name: second.title })
  const detail = within(dialog)
  expect(detail.getByRole('heading', { name: '文章摘要' })).toBeTruthy()
  expect(detail.getByText(second.summary)).toBeTruthy()
  expect(detail.queryByText(catalog.items[0].summary)).toBeNull()
  expect(detail.getByText(second.facts[0])).toBeTruthy()
  expect(detail.getByText(second.opinions[0])).toBeTruthy()
  expect(detail.getByText(second.uncertainties[0])).toBeTruthy()
  expect(detail.getByText(second.url, { exact: false })).toBeTruthy()
  expect(detail.getByRole('button', { name: '复制完整整理记录' })).toBeTruthy()
  fireEvent.keyDown(dialog, { key: 'Escape' })
  await waitFor(() => expect(trigger.ownerDocument.activeElement).toBe(trigger))
  expect(screen.queryByRole('dialog')).toBeNull()

  fireEvent.click(trigger)
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '关闭' }))
  await waitFor(() => expect(trigger.ownerDocument.activeElement).toBe(trigger))
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('discards old profile responses after the owning context changes', async () => {
  let resolve!: (value: ReturnType<typeof data>) => void
  const oldRest = vi.fn(() => new Promise<ReturnType<typeof data>>(done => { resolve = done }))
  const nextRest = vi.fn(async () => data('新 Profile 资料'))
  const view = render(<OrganizedLibrary ctx={{ rest: oldRest } as unknown as PluginContext} />)
  view.rerender(<OrganizedLibrary ctx={{ rest: nextRest } as unknown as PluginContext} />)
  expect(await screen.findByText('新 Profile 资料')).toBeTruthy()
  resolve(data('旧 Profile 私有资料'))
  await waitFor(() => expect(screen.queryByText('旧 Profile 私有资料')).toBeNull())
})

it('区分整篇复用与同址修订复用的分段，详情仍属于当前来源',async()=>{
  const base=data('工程手册')

  const catalog = {...base,
    latest_counts:{added:1,reused:0,reused_segments:8,reused_batches:2,awaiting_document:0,pending:0},
    items:[{...base.items[0],coverage:{complete:true,segments_total:9,segments_completed:9,reused_segments:8,reused_batches:2}}]}

  render(<OrganizedLibrary ctx={{rest:async()=>catalog} as unknown as PluginContext}/>)
  await screen.findByText(/更新长文时复用 2 批共 8 段/)
  expect(screen.getByText(/整篇复用 0/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'查看整理详情与来源'}))
  const dialog = within(await screen.findByRole('dialog'))
  expect(dialog.getByText(/已整理 9 \/ 9 段/)).toBeTruthy()
  expect(dialog.getByText(/其中 8 段沿用同一来源上版的整理结果/)).toBeTruthy()
  expect(dialog.getByText(/https:\/\/example.org\/source/)).toBeTruthy()
})

it('shows the exact groups and remaining ranges in the current document without another request', async () => {
  const base = data('手册')

  const coverage = { complete: true, segments_total: 11, segments_completed: 11, reused_segments: 7,
    reused_batches: 2, reused_groups: [[2, 5, 7], [8, 9, 10, 11]] }

  const rest = vi.fn().mockResolvedValue({ ...base, items: [{ ...base.items[0], coverage }] })
  render(<OrganizedLibrary ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '查看整理详情与来源' }))
  const detail = within(await screen.findByRole('dialog', { name: '手册' }))
  fireEvent.click(detail.getByText('核对分段范围'))
  expect(detail.getByText('第 2、5、7 段')).toBeTruthy()
  expect(detail.getByText('第 8、9、10、11 段')).toBeTruthy()
  expect(detail.getByText('第 1、3–4、6 段')).toBeTruthy()
  expect(rest).toHaveBeenCalledTimes(1)
})

it.each([undefined, [[1, 2], [2, 4]], [[1, 2], [3, 6]], [[1], [2, 3]]].map(reused_groups => ({ reused_groups })))(
  'does not invent a segment breakdown for legacy or inconsistent coverage %j',
  async ({ reused_groups }) => {
    const base = data('修订手册')
    const coverage = { complete: true, segments_total: 5, segments_completed: 5, reused_segments: 4, reused_batches: 2, reused_groups }
    const catalog = { ...base, items: [{ ...base.items[0], coverage }] }
    render(<OrganizedLibrary ctx={{ rest: async () => catalog } as unknown as PluginContext} />)
    fireEvent.click(await screen.findByRole('button', { name: '查看整理详情与来源' }))
    const detail = within(await screen.findByRole('dialog'))
    expect(detail.getByText(/其中 4 段沿用/)).toBeTruthy()
    expect(detail.queryByText('核对分段范围')).toBeNull()
  }
)
