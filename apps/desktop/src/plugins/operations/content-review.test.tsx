import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentReview, GenerateContent } from './content-review'

afterEach(cleanup)

it('requires the displayed phone suggestions again when another phone marks a line', async () => {
  const rest = vi.fn().mockResolvedValue({})
  const ctx = { rest } as unknown as PluginContext

  const row = { id: 'draft', asset_ids: ['cover'], content_revision: 'current', policy_version: 5,
    body: '第一行\n需要核实的时间', phone_feedback: { version: 'one', items: [{ line: 0, reason: '调整语气' }] } }

  const refresh = vi.fn().mockResolvedValue(undefined)
  const { rerender } = render(<ContentReview ctx={ctx} refresh={refresh} row={row} />)
  const approve = () => screen.getByRole('button', { name: '审核通过' }) as HTMLButtonElement
  expect(approve().disabled).toBe(true)
  expect(screen.getByText('标题 · 调整语气')).toBeTruthy()
  fireEvent.click(screen.getByLabelText('已核对本版手机修改建议'))
  expect(approve().disabled).toBe(false)
  const next = { ...row, phone_feedback: { version: 'two', items: [...row.phone_feedback.items, { line: 2, reason: '核对事实' }] } }
  rerender(<ContentReview ctx={ctx} refresh={refresh} row={next} />)
  expect(screen.getByText('正文第 2 行 · 核对事实')).toBeTruthy()
  expect(screen.getByText('需要核实的时间')).toBeTruthy()
  expect(approve().disabled).toBe(true)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByLabelText('已核对本版手机修改建议'))
  fireEvent.click(approve())
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/draft/approve', {
    method: 'POST', body: { expected_revision: 0, version: 5, content_revision: 'current', feedback_version: 'two' }
  }))
})

it('refuses inaccessible sources and confirms the editions displayed after refresh', async () => {
  const rest = vi.fn().mockResolvedValue({})
  const ctx = { rest } as unknown as PluginContext
  const refresh = vi.fn().mockResolvedValue(undefined)
  const row = {id:'draft', asset_ids:['cover'], content_revision:'current', policy_version:5}

  const {rerender} = render(<ContentReview ctx={ctx} refresh={refresh}
    row={{...row, material_problem:'引用来源正文不完整'}} />)

  const button = () => screen.getByRole('button', {name:'审核通过'})
  expect(screen.getByText('引用来源正文不完整')).toBeTruthy()
  expect(button()).toHaveProperty('disabled', true)
  fireEvent.click(button())
  expect(rest.mock.calls.some(([path]) => path.endsWith('/approve'))).toBe(false)
  rerender(<ContentReview ctx={ctx} refresh={refresh}
    row={{...row, source_signatures:{source:'organized:new'}}} />)
  fireEvent.click(button())
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/draft/approve', {
    method:'POST', body:{expected_revision:0,version:5,content_revision:'current',confirmed_sources:{source:'organized:new'}}
  }))
})

it('approves the displayed version for the account scheduler', async () => {
  const rest = vi.fn().mockResolvedValue({})
  const refresh = vi.fn().mockResolvedValue(undefined)
  render(<ContentReview ctx={{ rest } as unknown as PluginContext} refresh={refresh} row={{ id: 'draft', asset_ids: ['cover'], content_revision: 'digest', policy_version: 4 }} />)
  const button = screen.getByRole('button', { name: '审核通过' })
  expect(screen.queryByLabelText('发布时间')).toBeNull()
  fireEvent.click(button)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/draft/approve', {
    method: 'POST', body: { expected_revision: 0, version: 4, content_revision: 'digest' }
  }))
  expect(refresh).toHaveBeenCalledOnce()
})

it('keeps cancellation available when a scheduled draft loses a source', async () => {
  const rest = vi.fn().mockResolvedValue({})
  const row = { id: 'draft', material_problem: '来源资料不可用', release: { revision: 3, state: 'waiting_slot' } }
  render(<ContentReview ctx={{rest} as unknown as PluginContext} refresh={vi.fn()} row={row} />)
  expect(screen.queryByText(/等待账号自动排期/)).toBeNull()
  expect(screen.getByText(/取消旧排期/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '取消排期' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/draft/cancel-schedule',
    {method: 'POST', body: {expected_revision: 3}}))
})

it('cancels the exact saved schedule revision', async () => {
  const rest = vi.fn().mockResolvedValue({})
  render(<ContentReview ctx={{ rest } as unknown as PluginContext} refresh={async () => undefined} row={{ id: 'draft',
    release: { state: 'scheduled', revision: 3, publish_at: '2027-01-02T05:30:00Z' } }} />)
  expect(screen.queryByRole('button', { name: '审核通过' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '取消排期' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/draft/cancel-schedule', { method: 'POST', body: { expected_revision: 3 } }))
})

it('produces a manuscript without submitting a publication request', async () => {
  const rest = vi.fn(async (path: string) => path === '/policy' ? { version: 7 } : { detail: '已保存待审稿件' })
  render(<GenerateContent ctx={{ rest } as unknown as PluginContext} refresh={async () => undefined} />)
  fireEvent.click(screen.getByRole('button', { name: '生成图文' }))
  expect(await screen.findByText('已保存待审稿件')).toBeTruthy()
  expect(rest.mock.calls.map(([path]) => path)).toEqual(['/policy', '/content/generate'])
})

it('shows the actual visual rejection alongside its summary', () => {
  render(<ContentReview ctx={{} as PluginContext} refresh={async () => undefined} row={{
    id: 'draft', visual_check: { reason: '标题超出版面', issues: ['第1页右侧文字被截断'] }
  }} />)
  fireEvent.click(screen.getByText('查看图片评审详情'))
  expect(screen.getByText('第1页右侧文字被截断')).toBeTruthy()
})

it('shows an approved draft waiting for an account slot', () => {
  render(<ContentReview ctx={{} as PluginContext} refresh={async () => undefined} row={{ id: 'draft',
    release: { state: 'waiting_slot', revision: 3, publish_at: null, detail: '等待设置可用的发布时段或额度' } }} />)
  expect(screen.getByText(/等待账号自动排期/)).toBeTruthy()
  expect(screen.getByText('等待设置可用的发布时段或额度')).toBeTruthy()
  expect(screen.queryByRole('button',{name:'审核通过'})).toBeNull()
})

it('edits a release time with its original revision and a zoned timestamp', async () => {
  const rest = vi.fn().mockResolvedValue({})
  render(<ContentReview ctx={{rest} as unknown as PluginContext} refresh={async () => {}}
    row={{id:'draft',content_revision:'abc',release:{state:'scheduled',revision:4,publish_at:'2028-01-04T02:00:00Z'}}} />)
  fireEvent.click(screen.getByRole('button', {name:'修改排期时间'}))
  fireEvent.change(screen.getByLabelText('发布时间（本地时间）'), {target:{value:'2028-01-05T18:15'}})
  fireEvent.click(screen.getByRole('button', {name:'保存排期'}))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/draft/reschedule', {method:'POST',body:{
    expected_revision:4,content_revision:'abc',publish_at:new Date('2028-01-05T18:15').toISOString()
  }}))
})
