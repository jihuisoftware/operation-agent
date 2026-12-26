import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { RecentRunsPage } from './recent-runs-page'
import { scopedContext } from './workspace-state'

const owner = { connectionId: 'desktop', profile: 'local' }
const scope = { business_id: 'green', topic_id: 'spring' }

const run = {
  id: 'step:1',
  day: '2026-12-27',
  version: 3,
  stage: 'research',
  started: '2026-12-27T05:00:00Z',
  state: 'completed',
  detail: '已有三条资料'
}

const previous = { ...run, id: 'older:2', day: '2026-12-25', started: '2026-12-25T03:15:00Z' }
const earliest = { ...run, id: 'older:1', day: '2026-12-23', started: '2026-12-23T01:15:00Z' }

const usage = {
  tokens: 100,
  costs: { USD: '0.25' },
  requests: 3,
  followups: 2,
  exempt: 3,
  images: 0,
  unpriced: false,
  incomplete: false,
  attempts: 3,
  errors: 0,
  prompt: 81,
  output: 19,
  cache_read: 26,
  cache_write: 0
}

const sample = {
  attempts: 1,
  completed: 1,
  rate: '100',
  states: { completed: 1 },
  roles: [{ role: 'research', ...usage }],
  usage,
  output_errors: 0,
  without_usage: 0,
  tokens_each: '100',
  costs_each: { USD: '0.25' }
}

const snapshot = {
  ...scope,
  scope,
  day: run.day,
  version: run.version,
  group: 'manual',
  run: { ...run, ...sample },
  stages: [],
  total: usage
}

const result = {
  scope,
  stage: 'research',
  anchor: run.id,
  family: 'manual',
  choices: [previous, earliest],
  more: false,
  current: { ...run, ...sample },
  previous: { ...previous, ...sample, tokens_each: '150', costs_each: { USD: '0.3' } },
  change: { routes: 'same', completion_points: '0', tokens_each: '-50', costs_each: { USD: '-0.05' }, flags: [] }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function page(comparison: (query: URLSearchParams) => Promise<unknown>, selected = scope, supported = true) {
  const calls: string[] = []

  const rest = vi.fn(async (path: string) => {
    if (path.includes('/comparison?')) {
      calls.push(path)

      return comparison(new URLSearchParams(path.split('?')[1]))
    }

    if (path.includes('/receipts?')) {
      return { ...snapshot, scope: selected, comparison: supported ? 'manual' : undefined }
    }

    if (path.startsWith('/library/history')) {
      return { runs: [run], receipt_scope: selected }
    }

    return {}
  })

  const ctx = scopedContext({ rest } as unknown as PluginContext, owner, selected)

  return {
    calls,
    ui: (
      <MemoryRouter initialEntries={['/cron?record=step%3A1']}>
        <RecentRunsPage ctx={ctx} />
      </MemoryRouter>
    )
  }
}

async function open() {
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))

  return screen.findByRole('button', { name: '比较同类批次' })
}

it('只在主动比较时读取同类批次，可更换对照并打开原记录', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})

  const target = page(async query =>
    query.get('baseline') === earliest.id
      ? {
          ...result,
          previous: { ...earliest, ...sample },
          change: { ...result.change, tokens_each: '0', costs_each: { USD: '0' } }
        }
      : result
  )

  render(target.ui)
  const button = await open()
  expect(target.calls).toEqual([])
  fireEvent.click(button)
  const comparison = within(await screen.findByRole('region', { name: '信息采集批次对比' }))
  expect(target.calls).toEqual(['/runs/step%3A1/comparison?business_id=green&topic_id=spring'])
  expect(comparison.getByText(/每完成一次少用 50 Token/)).toBeTruthy()
  expect(comparison.getByText(/少 0.05 USD/)).toBeTruthy()
  expect(comparison.getByText('完成率')).toBeTruthy()
  expect(comparison.getAllByText('100%')).toHaveLength(2)
  expect(comparison.getAllByText('26')).toHaveLength(2)
  expect(comparison.getByText('不占日常额度')).toBeTruthy()
  fireEvent.change(comparison.getByLabelText('选择对照批次'), { target: { value: earliest.id } })
  await screen.findByText(/每完成一次用量相同/)
  expect(target.calls[1]).toContain('baseline=older%3A1')
  fireEvent.click(screen.getByRole('button', { name: '查看对照记录' }))
  expect(navigate).toHaveBeenCalledWith('/cron?tab=recent&record=older%3A1&business_id=green&topic_id=spring')
})

it('缺价、完成率下降时展示原因，不把未确认用量写成零', async () => {
  const target = page(async () => ({
    ...result,
    current: {
      ...result.current,
      attempts: 2,
      rate: '50',
      states: { failed: 1, completed: 1 },
      tokens_each: null,
      costs_each: null,
      usage: { ...usage, costs: {}, tokens: null, unpriced: true, incomplete: true }
    },
    change: {
      routes: 'unknown',
      completion_points: '-50',
      tokens_each: null,
      costs_each: null,
      flags: ['lower_completion', 'unpriced', 'unconfirmed']
    }
  }))

  render(target.ui)
  fireEvent.click(await open())
  const comparison = within(await screen.findByRole('region', { name: '信息采集批次对比' }))
  expect(comparison.getByText(/完成率下降 50 个百分点/)).toBeTruthy()
  expect(comparison.getByText(/费用回执不完整/)).toBeTruthy()
  expect(comparison.getAllByText('待核对').length).toBeGreaterThan(0)
  expect(comparison.queryByText(/少用|已节省|0 USD/)).toBeNull()
})

it('拒绝错误主题与错批次，重新读取无历史记录时清空旧比较', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ...result, scope: { ...scope, topic_id: 'elsewhere' } })
    .mockResolvedValueOnce(result)
    .mockResolvedValueOnce(result)
    .mockResolvedValueOnce({ ...result, choices: [], previous: null, change: null })

  render(page(fetch).ui)
  fireEvent.click(await open())
  await screen.findByRole('alert')
  expect(screen.queryByText(/少用 50/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '比较同类批次' }))
  fireEvent.change(await screen.findByLabelText('选择对照批次'), { target: { value: earliest.id } })
  await screen.findByRole('alert')
  expect(screen.queryByText(/少用 50/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '比较同类批次' }))
  await screen.findByText(/没有更早的同类批次/)
})

it('切换主题丢弃迟到的比较结果，旧服务没有新入口', async () => {
  let finish!: (value: unknown) => void

  const delayed = new Promise(resolve => {
    finish = resolve
  })

  const target = page(() => delayed)
  const { rerender } = render(target.ui)
  fireEvent.click(await open())
  await waitFor(() => expect(target.calls).toHaveLength(1))
  rerender(page(async () => result, { ...scope, topic_id: 'autumn' }, false).ui)
  await act(async () => {
    finish(result)
    await delayed
  })
  expect(screen.queryByText(/少用 50/)).toBeNull()
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
  await screen.findByRole('region', { name: '本次执行回执' })
  expect(screen.queryByRole('button', { name: '比较同类批次' })).toBeNull()
})

it('可翻到更早的对照批次，并返回较新一组', async () => {
  const target = page(async query =>
    query.get('before') === previous.id
      ? { ...result, choices: [earliest], previous: { ...earliest, ...sample } }
      : { ...result, choices: [previous], more: true }
  )

  render(target.ui)
  fireEvent.click(await open())
  fireEvent.click(await screen.findByRole('button', { name: '更早批次' }))
  const back = await screen.findByRole('button', { name: '较新批次' })
  expect(target.calls.at(-1)).toContain('before=older%3A2')
  expect(screen.getByLabelText<HTMLSelectElement>('选择对照批次').value).toBe(earliest.id)
  fireEvent.click(back)
  await screen.findByRole('button', { name: '更早批次' })
  expect(target.calls.at(-1)).not.toContain('before=')
  expect(screen.getByLabelText<HTMLSelectElement>('选择对照批次').value).toBe(previous.id)
})

it('同类步骤显示实际产出与缺口，明确区分历史未留存和零新增', async () => {
  const target = page(async () => ({
    ...result,
    previous: { ...result.previous, output: null },
    current: {
      ...result.current,
      output: {
        observations: 1,
        expected: 1,
        counts: { attempted: 3, succeeded: 2, new: 0, failed: 1, duplicate_content: 2, private: 'must-not-display' },
        scores: {}
      }
    },
    change: {
      routes: 'same',
      inputs: 'unknown',
      completion_points: '0',
      tokens_each: null,
      costs_each: null,
      flags: ['output_unknown']
    }
  }))

  render(target.ui)
  fireEvent.click(await open())
  const table = within(await screen.findByRole('table', { name: '批次完成率和模型消耗' }))
  const row = table.getByRole('row', { name: /新增资料/ })
  expect(
    within(row)
      .getAllByRole('cell')
      .map(node => node.textContent)
  ).toEqual(['未留存', '0'])
  expect(screen.getByText(/有步骤缺少产出记录/)).toBeTruthy()
  expect(screen.queryByText(/must-not-display/)).toBeNull()
})
