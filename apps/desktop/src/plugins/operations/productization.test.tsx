import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { PluginContext } from '@hermes/plugin-sdk'
import { CoffeeDemo } from './coffee-demo'
import { WritingTrial } from './writing-trial'
import { Objectives } from './objectives'
import { catalog } from './plan-fixtures'
import { initialPlan, workMode } from './plan-config'
import { EvidenceStorage } from './evidence-storage'
import { ThreadNote } from './thread-note'

afterEach(cleanup)

it('resets offline changes without invoking a service', () => {
  const close = vi.fn()
  const first = render(<CoffeeDemo close={close} />)
  fireEvent.click(screen.getByText('手写'))
  fireEvent.change(screen.getByLabelText('修改示例正文'), { target: { value: '临时内容' } })
  fireEvent.click(screen.getByText('模拟审核通过'))
  expect(screen.getByText(/实际发布 0 篇/)).toBeTruthy()
  fireEvent.click(screen.getByText('退出演示'))
  expect(close).toHaveBeenCalledOnce()
  first.unmount()
  render(<CoffeeDemo close={close} />)
  expect(screen.queryByDisplayValue('临时内容')).toBeNull()
})

it('uses a single draft intent without starting or saving a plan', async () => {
  const first = catalog('咖啡店')
  first.version = 0
  const policy = initialPlan(first)
  expect(workMode(policy)).toBe('content')
  const rest = vi.fn().mockResolvedValue({ state: 'completed', draft: 'one' })
  const navigate = vi.fn()
  render(
    <WritingTrial
      scope={{ business_id: 'cafe', topic_id: 'beans' }}
      navigate={navigate}
      ctx={{ rest } as unknown as PluginContext}
      policy={policy}
      version={0}
    />
  )
  fireEvent.click(screen.getByText('试写一篇'))
  expect(await screen.findByText('打开试写草稿')).toBeTruthy()
  expect(rest).toHaveBeenCalledOnce()
  expect(rest.mock.calls[0][0]).toBe('/operator/try-writing')
  fireEvent.click(screen.getByText('打开试写草稿'))
  expect(navigate).toHaveBeenCalledWith('/create?draft=one&business_id=cafe&topic_id=beans')
})

it('preserves local drafts across stale direction responses', () => {
  const props = { initial: { revision: 1 }, ctx: {} as PluginContext, epoch: 1, disabled: false, refresh: vi.fn() }
  const view = render(<Objectives {...props} />)
  fireEvent.change(screen.getByLabelText('本月目标'), { target: { value: '复访' } })
  view.rerender(<Objectives {...props} initial={{ revision: 2, month: '互动' }} />)
  expect(screen.getByText(/目标已变化/)).toBeTruthy()
  expect(screen.getByDisplayValue('复访')).toBeTruthy()
  fireEvent.click(screen.getByText('读取最新版'))
  expect(screen.getByDisplayValue('互动')).toBeTruthy()
})

it('requires storage preview before cleanup and sends its revision', async () => {
  const summary = { settings: { days: 30, automatic: false }, database_bytes: 20, reusable_bytes: 0, categories: [] }
  const rest = vi
    .fn()
    .mockResolvedValueOnce(summary)
    .mockResolvedValueOnce({ token: 'receipt', steps: 1, screenshots: 1, bytes: 1, asset_bytes: 0 })
    .mockResolvedValueOnce({ ...summary, steps_deleted: 1, screenshots_deleted: 1 })
  render(<EvidenceStorage ctx={{ rest } as unknown as PluginContext} />)
  await screen.findByText(/数据库占用/)
  fireEvent.click(screen.getByText('查看空间与清理预览'))
  fireEvent.click(await screen.findByText('确认清理到期记录'))
  await screen.findByText(/已清理 1 条/)
  expect(rest.mock.calls.at(-1)?.[1].body).toEqual({ token: 'receipt' })
})

it('deletes the scoped thread note and disables future context', async () => {
  const rest = vi
    .fn()
    .mockResolvedValueOnce({ revision: 1, epoch: 2, text: '周末', enabled: true })
    .mockResolvedValueOnce({ revision: 2, epoch: 2, text: '', enabled: false })
  render(<ThreadNote ctx={{ rest } as unknown as PluginContext} id="t" />)
  fireEvent.click(screen.getByText('查看本次讨论的跟进记录'))
  fireEvent.click(await screen.findByText('删除备注并关闭记忆'))
  await screen.findByText(/后续生成的方案/)
  expect(rest.mock.calls[1][1].body.note).toEqual({ revision: 1, epoch: 2, text: '', enabled: false })
})
