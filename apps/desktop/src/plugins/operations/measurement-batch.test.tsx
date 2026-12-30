import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Batch } from './measurement-requests'
import { OperatorPage } from './operator-page'
import { MeasurementHistory, WeeklyMeasurements } from './weekly-measurements'

const metric = { name: '有效咨询', definition: '按访客去重', unit: '次', window_hours: 24, weekday: 4 }
const batch = { timezone: 'Asia/Shanghai', key: 'group-key' }

const group = {
  topic_id: 'other', topic: '咖啡', revision: 2, week_start: '2026-11-02', today: '2026-11-06',
  review_on: '2026-11-05', due: true, pending: 2, recorded: 1, batch,
  items: [
    { action_id: 'demo/first&second', title: '手冲', day: '2026-11-03', state: 'missing' as const },
    { action_id: 'blank', title: '摩卡', day: '2026-11-04', state: 'missing' as const },
    { action_id: 'third', title: '冷萃', day: '2026-11-02', state: 'recorded' as const, value: 2, observed_day: '2026-11-02' }
  ]
}

const plan = {
  active: true, business_id: 'shop', epoch: 1, objectives: { revision: 2, review_metric: metric },
  measurement_reviews: [group], stops: [], reports: [], tasks: [], experiences: [], candidates: [], drafts: [], browse: false
}

const root = '/operator/weekly-measurements/'
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const proof = 'd'.repeat(64)

function response(body: Batch) {
  return { state: 'preview', review: proof, items: body.items.map(item => ({
    action_id: item.action_id, state: item.action_id === 'third' ? 'recorded' : 'new', later_sample: item.action_id === 'third'
  })) }
}

function fixture(reply: (op: string, body: Batch) => unknown) {
  const rest = vi.fn(async (path: string, options?: { body: Batch }) => {
    if (path.startsWith(root)) {
      return reply(path.slice(root.length), options!.body)
    }

    if (path === '/operator') {return plan}
    throw Error('意外请求 ' + path)
  })

  const ctx = { rest } as unknown as PluginContext

  return { ctx, rest, refresh: vi.fn(), actions: () => rest.mock.calls.filter(([path]) => path.startsWith(root)).map(([path]) => path.slice(root.length)) }
}

async function open() {
  fireEvent.click(await screen.findByText(/咖啡 · 2026-11-02/))
  await click('批量登记读数')
  await screen.findByRole('dialog')
}

async function prepare() {
  await open()
  change('统一观察日期', group.today)
  await click('填入空白日期')
  change('第 1 篇实际读数', '0')
  await click('预览本批读数')
  await screen.findByRole('region', { name: '批量登记预览' })
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('今日安排按原主题提交，保留零值，空行跳过，统一日期不覆盖逐篇填写，确认后刷新', async () => {
  const f = fixture((op, body) => op === 'preview' ? response(body) : { state: 'saved', saved: 1 })
  render(<OperatorPage ctx={f.ctx} tab="reports" />)
  await open()
  expect(screen.getByRole('dialog').textContent).toContain('按访客去重')
  await click('预览本批读数')
  expect((await screen.findByRole('alert')).textContent).toContain('至少填写')
  expect(f.actions()).toEqual([])
  change('第 3 篇观察日期', '2026-11-02')
  change('第 3 篇采样时刻', '16:13')
  change('第 3 篇实际读数', '2')
  change('统一观察日期', group.today)
  await click('填入空白日期')
  change('第 1 篇实际读数', '0')
  await click('预览本批读数')
  const preview = within(await screen.findByRole('region', { name: '批量登记预览' }))
  expect(preview.queryByText(/摩卡/)).toBeNull()
  expect(preview.getByText(/同日另有更晚的采样/)).toBeTruthy()
  expect(f.actions()).toEqual(['preview'])

  const body = {
    target_topic: 'other', key: batch.key, week_start: group.week_start,
    items: [
      { action_id: 'demo/first&second', day: group.today, time: '', value: 0 },
      { action_id: 'third', day: '2026-11-02', time: '16:13', value: 2 }
    ]
  }

  expect(f.rest).toHaveBeenCalledWith(root + 'preview', { method: 'POST', body })
  await click('返回修改')
  expect(screen.getByLabelText<HTMLInputElement>('第 1 篇实际读数').value).toBe('0')
  await click('预览本批读数')
  await click('确认登记 1 篇')
  expect(await screen.findByText('已登记 1 篇作品的经营指标。')).toBeTruthy()
  expect(f.rest).toHaveBeenCalledWith(root + 'save', { method: 'POST', body: { ...body, review: proof } })
  await waitFor(() => expect(f.rest.mock.calls.filter(([path]) => path === '/operator')).toHaveLength(2))
})

it('提交回执丢失仅核对，恢复后不重复写入', async () => {
  let disconnected = true

  const f = fixture((op, body) => {
    if (op === 'preview') {return response(body)}

    if (op === 'check' && !disconnected) {return { state: 'recorded', saved: 0 }}
    throw Error('offline')
  })

  render(<WeeklyMeasurements {...f} day="" loadError="" plan={plan} />)
  await prepare()
  await click('确认登记 1 篇')
  expect((await screen.findByRole('alert')).textContent).toContain('未确认')
  expect(f.actions()).toEqual(['preview', 'save', 'check'])
  expect(screen.queryByText('返回修改')).toBeNull()
  disconnected = false
  await click('仅核对本批读数')
  await screen.findByText('已核对全部读数，无需重复登记。')
  expect(f.actions()).toEqual(['preview', 'save', 'check', 'check'])
  expect(f.refresh).toHaveBeenCalledTimes(1)
})

it('确认时发现冲突保留输入，不自动重试或改写原记录', async () => {
  const f = fixture((op, body) => {
    if (op === 'preview') {return response(body)}
    throw Error('409: {"detail":"同一时刻读数冲突"}')
  })

  render(<WeeklyMeasurements {...f} day="" loadError="" plan={plan} />)
  await prepare()
  await click('确认登记 1 篇')
  expect((await screen.findByRole('alert')).textContent).toContain('同一时刻读数冲突')
  expect(screen.getByLabelText<HTMLInputElement>('第 1 篇实际读数').value).toBe('0')
  expect(f.actions()).toEqual(['preview', 'save'])
  expect(f.refresh).not.toHaveBeenCalled()
})

it('更换账号范围关闭旧确认，旧服务和只读历史日期不出现登记操作', async () => {
  const f = fixture((_, body) => response(body))
  const { rerender } = render(<WeeklyMeasurements {...f} day="" loadError="" plan={plan} />)
  await prepare()
  const next = { ...plan, measurement_reviews: [{ ...group, batch: { ...batch, key: 'new-account' } }] }
  rerender(<WeeklyMeasurements {...f} day="" loadError="" plan={next} />)
  expect(screen.queryByRole('dialog')).toBeNull()
  rerender(<WeeklyMeasurements {...f} day="" loadError="" plan={{ ...plan, measurement_reviews: [{ ...group, batch: undefined }] }} />)
  expect(screen.queryByText('批量登记读数')).toBeNull()
  const prior = { ...plan, measurement_history: [{ ...group, week_end: '2026-11-08', metric: { ...metric, name: '上周到店' } }] }
  rerender(<MeasurementHistory {...f} day={group.week_start} loadError="" plan={prior} />)
  expect(screen.queryByText('批量登记读数')).toBeNull()
  rerender(<MeasurementHistory {...f} day="" loadError="" plan={prior} />)
  await open()
  expect(screen.getByRole('dialog').textContent).toContain('上周到店')
  expect(f.actions()).toEqual(['preview'])
})

it('重读未找到整批数据时保留录入内容，必须重新预览才能保存', async () => {
  const f = fixture((op, body) => {
    if (op === 'preview') {return response(body)}

    if (op === 'check') {return { state: 'missing', missing: [body.items[0].action_id] }}
    throw Error('offline')
  })

  render(<WeeklyMeasurements {...f} day="" loadError="" plan={plan} />)
  await prepare()
  await click('确认登记 1 篇')
  expect((await screen.findByRole('alert')).textContent).toContain('未自动重试')
  expect(f.actions()).toEqual(['preview', 'save', 'check'])
  expect(screen.queryByText('确认登记 1 篇')).toBeNull()
  expect(screen.getByLabelText<HTMLInputElement>('第 1 篇实际读数').value).toBe('0')
})

it('预览返回的作品不匹配时不允许确认', async () => {
  const f = fixture((_, body) => ({ ...response(body), items: [{ action_id: 'elsewhere', state: 'new', later_sample: false }] }))
  render(<WeeklyMeasurements {...f} day="" loadError="" plan={plan} />)
  await open()
  change('第 1 篇观察日期', group.today)
  change('第 1 篇实际读数', '7')
  await click('预览本批读数')
  expect((await screen.findByRole('alert')).textContent).toContain('预览与所选作品不一致')
  expect(f.actions()).toEqual(['preview'])
  expect(screen.queryByText('确认登记 1 篇')).toBeNull()
})
