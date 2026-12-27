import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { OperatorPage } from './operator-page'
import { PublicationMeasurements } from './publication-measurements'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const metric = { name: '有效咨询', definition: '按访客去重', unit: '次', window_hours: 24, weekday: 5 }

const base = {
  active: true, epoch: 3, business_id: 'shop', browse: false, reports: [], tasks: [],
  stops: [], experiences: [], candidates: [], drafts: []
}

const group = {
  topic_id: 'first', topic: '咖啡', revision: 4, review_on: '2026-11-06', week_start: '2026-11-02', today: '2026-11-06',
  due: true, pending: 2, recorded: 1,
  items: [
    { action_id: 'first&tab=other', day: '2026-11-03', title: '同名作品', state: 'missing' },
    { action_id: 'second', day: '2026-11-04', title: '拿铁', state: 'conflict' },
    { action_id: 'third', day: '2026-11-05', title: '美式', state: 'recorded', value: 0, observed_day: '2026-11-06' }
  ]
}

it('saves the explicit business review criterion without parsing the free text or changing any task', async () => {
  const initial = { revision: 3, week: '读者复访', measure: '也要看留言' }
  const rest = vi.fn().mockResolvedValue({ ...base, objectives: initial })
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText('经营目标与每周复盘'))
  fireEvent.click(screen.getByText(/经营目标与视觉档案/))
  const submit = screen.getByRole<HTMLButtonElement>('button', { name: '保存并确认本期目标' })
  fireEvent.click(screen.getByLabelText('在今日安排提醒本周指标复盘'))
  expect(submit.disabled).toBe(true)

  for (const [label, value] of [
    ['复盘指标名称', metric.name], ['复盘统计口径', metric.definition], ['复盘单位（选填）', metric.unit],
    ['复盘观察时长（小时）', '24'], ['本周从哪天开始提醒', '5']
  ]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } })
  }

  fireEvent.click(submit)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/operator/objectives', {
    method: 'POST', body: { ...initial, epoch: 3, review_metric: metric }
  }))
  expect(rest.mock.calls.map(([path]) => path).every(path => ['/operator', '/operator/objectives'].includes(path))).toBe(true)
})

it('counts only due gaps and opens the exact original post without a write', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})

  const rest = vi.fn().mockResolvedValue({ ...base, objectives: { revision: 4, review_metric: metric }, measurement_reviews: [
    group, { ...group, topic_id: 'east', topic: '另一个方向', due: false },
    { ...group, topic_id: 'stale', topic: '已撤销目标', revision: 3 },
    { ...group, topic_id: 'closed', topic: '待登录', unavailable: true }
  ] })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  const review = within(await screen.findByRole('region', { name: '本周指标复盘' }))
  expect(review.getByRole('heading').textContent).toContain('2 篇待核对')
  expect(review.getByText(/另一个方向.*起提醒/)).toBeTruthy()
  expect(review.getByText(/待登录.*暂无法核对/)).toBeTruthy()
  expect(review.queryByText(/已撤销目标/)).toBeNull()
  const summary = review.getByText(/咖啡.*已登记 1 篇/)
  fireEvent.click(summary)
  const items = within(summary.parentElement!)
  expect(items.getByText(/读数冲突/)).toBeTruthy()
  expect(items.getByText(/0次 · 2026-11-06/)).toBeTruthy()
  fireEvent.click(items.getAllByRole('button', { name: '查看原发布记录' })[0])
  expect(navigate).toHaveBeenCalledExactlyOnceWith('/content?tab=published&record=first%26tab%3Dother&business_id=shop&topic_id=first')
  expect(rest.mock.calls).toEqual([['/operator']])
})

it('copies a weekly definition only on request, leaving the value and sampling time blank', async () => {
  const rest = vi.fn().mockResolvedValue({ key: 'original', day: '2026-11-03', today: '2026-11-06', timezone: 'Asia/Shanghai',
    review_metric: metric, has_post_id: true, items: [] })

  render(<PublicationMeasurements binding="original" ctx={{ rest } as unknown as PluginContext} identity="action" />)
  fireEvent.click(screen.getByRole('button', { name: '登记经营指标' }))
  const copy = await screen.findByRole('button', { name: '沿用本周口径' })
  expect(screen.getByLabelText<HTMLInputElement>('指标名称').value).toBe('')
  fireEvent.click(copy)
  expect(screen.getByLabelText<HTMLInputElement>('指标名称').value).toBe(metric.name)
  expect(screen.getByLabelText<HTMLInputElement>('统计口径').value).toBe(metric.definition)
  expect(screen.getByLabelText<HTMLInputElement>('观察时长（小时）').value).toBe('24')
  expect(screen.getByLabelText<HTMLInputElement>('实际读数').value).toBe('')
  expect(screen.getByLabelText<HTMLInputElement>('采样时刻（选填）').value).toBe('')
  expect(rest.mock.calls).toEqual([['/content/publications/action/metrics']])
})
