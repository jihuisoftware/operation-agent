import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { RunReceipts } from './run-receipts'

afterEach(cleanup)

const scope = { business_id: 'store', topic_id: 'tea' }

const run = { id: 'inbox-round', stage: 'dm', state: 'running', detail: '', started: '2027-01-02T02:15:00Z', ended: null }

const attempts = { reserved: 3, limit: 3, sites: 2, question: 1, suggested: 1, pending: 1, incomplete: 0 }

const receipt = { scope, day: '2027-01-02', version: 2, group: 'single', stages: [], total: null,
  run: { ...run, roles: [], usage: null } }

it('separates reserved attempts from usage and shows unsettled work after interruption', async () => {
  const rest = vi.fn().mockResolvedValueOnce({ ...receipt, run: { ...receipt.run, inbox_drafts: attempts } })
    .mockResolvedValueOnce({ ...receipt, run: { ...receipt.run, state: 'interrupted',
      inbox_drafts: { ...attempts, pending: 0, incomplete: 1 } } })

  render(<RunReceipts ctx={{ rest } as unknown as PluginContext} run={run} scope={scope} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '核对执行与消耗' }))
  const panel = within(await screen.findByRole('region', { name: '自动拟稿回执' }))

  expect(panel.getByText(/占用 3\/3 个名额 · 涉及 2 个站点/)).toBeTruthy()
  expect(panel.getByText(/已存草稿 1 条 · 待补充事实 1 条/)).toBeTruthy()
  expect(panel.getByText(/等待拟稿结果 1 条/)).toBeTruthy()
  expect(panel.getByText(/拟稿不发送回复/)).toBeTruthy()
  expect(screen.getByText('未记录模型调用')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '刷新执行回执' }))
  await screen.findByText(/未保存结果 1 条/)
  expect(screen.queryByText(/等待拟稿结果/)).toBeNull()

  for (const request of rest.mock.calls) {
    expect(request).toEqual(['/runs/inbox-round/receipts?business_id=store&topic_id=tea'])
  }
})

it('never infers a draft count from an older run description', async () => {
  const rest = vi.fn().mockResolvedValue({ ...receipt, run: { ...receipt.run, detail: '已拟稿 3 条' } })

  render(<RunReceipts ctx={{ rest } as unknown as PluginContext} run={run} scope={scope} />)
  fireEvent.click(screen.getByRole('button', { name: '核对执行与消耗' }))
  await screen.findByRole('region', { name: '本次执行回执' })
  expect(screen.queryByRole('region', { name: '自动拟稿回执' })).toBeNull()
})
