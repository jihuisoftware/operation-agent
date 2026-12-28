import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { PublicationMeasurements } from './publication-measurements'
import { MeasurementHistory, WeeklyMeasurements } from './weekly-measurements'

const day = '2026-11-05'
const metric = { name: '有效咨询', definition: '按访客去重', unit: '次', window_hours: 24, weekday: 4 }
const work = { action_id: 'first&second', title: '手冲', day, state: 'conflict' as const, observed_day: day }
const batch = { key: 'write-binding', timezone: 'Asia/Shanghai' }

const group = {
  topic_id: 'original', topic: '咖啡', today: '2026-11-06', week_start: '2026-11-02',
  revision: 4, review_on: day, due: true, batch, evidence_key: 'read-binding', items: [work], pending: 1, recorded: 0
}

const plan = {
  active: true, business_id: 'business', objectives: { review_metric: metric, revision: 4 },
  measurement_reviews: [group], measurement_history: [{ ...group, metric, week_end: '2026-11-08' }]
}

const root = '/operator/weekly-measurements/'
const observed = '2026-11-05T01:15:00+00:00'
const current = { day, observed_at: observed, state: 'conflict' }

const zero = {
  value: 0, day, observed_at: observed, recorded_at: '2026-11-06T04:00:00Z', source: 'registration', attribution: 'both', surface: null,
  current: true, conflict: true, early: false
}

const incoming = { ...zero, value: 9, source: 'import', surface: 'web', attribution: 'manuscript' }

const first = {
  snapshot: 'c'.repeat(64), page: 1, pages: 1, total: 2, timezone: batch.timezone, current,
  items: [zero, incoming]
}

const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const change = (name: string, value: string) => fireEvent.change(screen.getByLabelText(name), { target: { value } })
const view = () => screen.findByRole('list', { name: '同口径采样' })

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function setup(send: (path: string, body?: unknown) => unknown, history = false) {
  const rest = vi.fn(async (path: string, options: { body?: unknown }) => send(path, options.body))
  const ctx = { rest } as unknown as PluginContext
  const props = { ctx, refresh: vi.fn(), day: history ? day : '', loadError: '', plan }
  const Component = history ? MeasurementHistory : WeeklyMeasurements
  const page = render(<Component {...props} />)
  fireEvent.click(screen.getByText(/咖啡 · 2026-11-02/))

  return { props, rest, page }
}

it('从冲突明细补充真实的新采样，确认前不写入，丢失回执后仅核对', async () => {
  const { rest, props } = setup(path => {
    if (path === root + 'evidence') {return first}

    if (path === root + 'preview') {
      return { state: 'preview', review: 'a'.repeat(64), items: [{ action_id: work.action_id, state: 'new', later_sample: false }] }
    }

    if (path === root + 'save') {throw Error('offline')}

    return { state: 'recorded', saved: 0 }
  })

  expect(rest).not.toHaveBeenCalled()
  await click('查看采样明细')
  const list = within(await view())
  expect(list.getByText('0次')).toBeTruthy()
  expect(list.getByText('9次')).toBeTruthy()
  expect(list.getAllByText(/同刻冲突/)).toHaveLength(2)
  expect(list.getByText(/原发布记录登记.*原稿、发布动作与平台作品/)).toBeTruthy()
  expect(list.getByText(/指标导入.*网页.*按原稿/)).toBeTruthy()
  expect(list.getAllByText(/入库于/)).toHaveLength(2)
  expect(rest).toHaveBeenCalledWith(root + 'evidence', {
    method: 'POST',
    body: { key: 'read-binding', week_start: group.week_start, action_id: work.action_id, target_topic: group.topic_id, page: 1 }
  })
  await click('补充较新采样')
  expect(screen.getByRole('dialog').textContent).toContain('09:15')
  expect(screen.getByLabelText<HTMLInputElement>('第 1 篇实际读数').value).toBe('')
  expect(screen.queryByText('统一观察日期')).toBeNull()
  change('第 1 篇观察日期', day)
  change('第 1 篇采样时刻', '09:16')
  change('第 1 篇实际读数', '3')
  await click('预览新采样')
  await screen.findByRole('region', { name: '批量登记预览' })

  const body = { key: batch.key, target_topic: group.topic_id, week_start: group.week_start,
    after: first.snapshot, items: [{ action_id: work.action_id, day, time: '09:16', value: 3 }] }

  expect(rest).toHaveBeenLastCalledWith(root + 'preview', { method: 'POST', body })
  await click('确认登记 1 篇')
  await screen.findByText('已核对全部读数，无需重复登记。')
  expect(rest.mock.calls.map(([path]) => path)).toEqual(['evidence', 'preview', 'save', 'check'].map(op => root + op))
  expect(rest).toHaveBeenLastCalledWith(root + 'check', { method: 'POST', body })
  expect(props.refresh).toHaveBeenCalledTimes(1)
})

it('历史日期只读，按原快照翻页，明细变化后停在提示而非显示旧行', async () => {
  const initial = { ...first, pages: 2, total: 11, items: Array(10).fill(zero) }

  const { rest } = setup((_, body) => (body as { page: number }).page === 1 ? initial :
    { ...initial, page: 2, snapshot: 'e'.repeat(64), items: [incoming] }, true)

  await click('查看采样明细')
  await view()
  expect(screen.queryByText('补充较新采样')).toBeNull()
  await click('下一页采样')
  expect((await screen.findByRole('alert')).textContent).toContain('采样明细已变化')
  expect(screen.queryByText('9次')).toBeNull()
  expect(rest.mock.calls[1][1].body).toMatchObject({ page: 2, snapshot: first.snapshot })
  await click('刷新采样')
  await view()
  expect(rest.mock.calls[2][1].body).not.toHaveProperty('snapshot')
})

it('原发布登记页只请求所选口径，不带入读数，区分空值和早于许可的采样', async () => {
  const item = { ...metric, conflict: false, day, value: null, evidence_key: 'specific-reading' }

  const rest = vi.fn(async (path: string, options?: { body?: unknown }) => path.endsWith('/evidence') ? {
    ...first, current: { state: 'unknown', observed_at: null, day },
    items: [{ ...zero, observed_at: null, conflict: false, value: null }, { ...incoming, current: false, early: true, conflict: false }]
  } : options?.body ? { state: 'saved', later_sample: false } :
    { key: 'binding', day, today: day, timezone: batch.timezone, earliest_time: '', items: [item] })

  render(<PublicationMeasurements binding="binding" ctx={{ rest } as unknown as PluginContext} identity="article&1" />)
  await click('登记经营指标')
  await click('查看采样明细')
  const list = within(await view())
  expect(list.getByText('缺少读数')).toBeTruthy()
  expect(list.getByText(/早于原发布许可/)).toBeTruthy()
  expect(list.getByText(/未填时刻/)).toBeTruthy()
  expect(rest).toHaveBeenLastCalledWith('/content/publications/article%261/metrics/evidence', {
    method: 'POST', body: { key: 'binding', criterion: 'specific-reading', page: 1 }
  })
  await click('补充较新采样')
  expect(screen.getByLabelText<HTMLInputElement>('实际读数').value).toBe('')
  expect(screen.getByLabelText<HTMLInputElement>('观察日期').value).toBe('')
  expect(screen.getByLabelText<HTMLInputElement>('统计口径').readOnly).toBe(true)
  change('观察日期', day)
  change('采样时刻（选填）', '11:30')
  change('实际读数', '0')
  await click('保存较新采样')
  await screen.findByText('已登记公开指标。')
  expect(rest).toHaveBeenCalledWith('/content/publications/article%261/metrics', {
    method: 'POST', body: { name: metric.name, definition: metric.definition, unit: metric.unit,
      window_hours: 24, key: 'binding', after: first.snapshot, day, time: '11:30', value: 0 }
  })
})

it('旧后台无入口，切换登记范围时关闭旧账号明细', async () => {
  const { page, props } = setup(() => first)
  await click('查看采样明细')
  await view()
  page.rerender(<WeeklyMeasurements {...props} plan={{ ...plan, measurement_reviews: [{ ...group, evidence_key: undefined }] }} />)
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByText('查看采样明细')).toBeNull()
})
