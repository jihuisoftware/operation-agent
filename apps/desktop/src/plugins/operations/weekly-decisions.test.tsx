import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { OperatorPage } from './operator-page'
import { WeeklySummary } from './weekly-decisions'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const record = { id: 'key', day: '2026-12-23', topic: '咖啡', topic_id: 'original', judgment: '到店增加',
  next_action: '试写选豆', reconsider_if: '复访减少', evidence: [{ name: '咨询', value: 0, unit: '次' }],
  evidence_count: 3, withdrawal_key: 'snapshot' }

const plan = { active: true, epoch: 8, business_id: 'shop', weekly: [record], browse: false,
  reports: [], stops: [], experiences: [], candidates: [], drafts: [], tasks: [] }

const source = { id: record.id, business_id: 'shop', topic_id: 'original', items: [
  { name: '咨询', value: 0, unit: '次', day: record.day, definition: '按访客去重', account_group: 1,
    window_hours: 24, platform: 'xiaohongshu', action_id: 'post&extra' },
  { unavailable: true },
  { name: '到店', value: null, day: record.day, definition: '到店核销', account_group: 2,
    window_hours: 48, platform: 'forum' }
] }

const receipt = { id: 'key', withdrawn_at: '2026-12-24T11:00:00Z' }
const path = '/operator/weekly/key/evidence?target_topic=original'
const withdraw = '/operator/weekly/key/withdraw'

it('expands public citations in the originating topic without sending any action', async () => {
  const rest = vi.fn().mockResolvedValue(source)
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<WeeklySummary ctx={{ rest } as unknown as PluginContext} data={plan} readOnly refresh={vi.fn()} />)
  expect(screen.queryByRole('button', { name: '撤回这条判断' })).toBeNull()
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '核对引用读数 · 3 条' }))
  expect(await screen.findByText('咨询 0次')).toBeTruthy()
  expect(screen.getByText('第 2 条原读数已不可用')).toBeTruthy()
  expect(screen.getByText('到店 缺少读数')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看原发布记录' }))
  expect(navigate).toHaveBeenCalledExactlyOnceWith('/content?tab=published&record=post%26extra&business_id=shop&topic_id=original')
  expect(rest.mock.calls).toEqual([[path]])
})

it('asks for explicit confirmation and stops showing the next action, keeping the judgment', async () => {
  const rest = vi.fn(async (url: string) => url === withdraw ? receipt : plan)
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="reports" />)
  fireEvent.click(await screen.findByText('经营目标与每周复盘'))
  fireEvent.click(screen.getByRole('button', { name: '撤回这条判断' }))
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(rest.mock.calls).toEqual([['/operator']])
  fireEvent.click(screen.getByRole('button', { name: '撤回这条判断' }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  expect(await screen.findByText(/原判断 · 到店增加/)).toBeTruthy()
  expect(screen.queryByText(/试写选豆/)).toBeNull()
  expect(screen.getByText(/后续研读不再沿用/)).toBeTruthy()
  expect(rest).toHaveBeenCalledWith(withdraw, {
    method: 'POST', body: { target_topic: 'original', epoch: 8, revision: 'snapshot' }
  })
  await waitFor(() => expect(rest.mock.calls.filter(([url]) => url === '/operator')).toHaveLength(2))
})

it('rechecks a lost withdrawal without repeating it or accepting evidence from a different topic', async () => {
  const rest = vi.fn().mockRejectedValueOnce(new Error('断线'))
    .mockResolvedValueOnce({ ...source, ...receipt, topic_id: 'different' })
    .mockResolvedValueOnce({ ...source, ...receipt })

  render(<WeeklySummary ctx={{ rest } as unknown as PluginContext} data={plan} readOnly={false} refresh={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: '撤回这条判断' }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  const verify = await screen.findByRole('button', { name: '仅核对撤回结果' })
  expect(screen.queryByText(/试写选豆/)).toBeNull()
  fireEvent.click(verify)
  expect(await screen.findByText(/已撤回/)).toBeTruthy()
  expect(rest.mock.calls.map(([url]) => url)).toEqual([withdraw, path, path])
})

it('hides an outdated recommendation if opening its citations reveals a correction', async () => {
  const rest = vi.fn().mockResolvedValue({ ...source, superseded: true })
  render(<WeeklySummary ctx={{ rest } as unknown as PluginContext} data={plan} readOnly={false} refresh={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: '撤回这条判断' }))
  fireEvent.click(screen.getByRole('button', { name: '核对引用读数 · 3 条' }))
  expect(await screen.findByText('指标已更新，本周判断已停用')).toBeTruthy()
  expect(screen.queryByRole('button', { name: '确认撤回' })).toBeNull()
  expect(screen.queryByText(/试写选豆/)).toBeNull()
  expect(rest.mock.calls).toEqual([[path]])
})
