import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { RecentRunsPage } from './recent-runs-page'
import { scopedContext } from './workspace-state'

const owner = { connectionId: 'here', profile: 'example' }
const scope = { business_id: 'tea', topic_id: 'green' }
const run = { id: 'job:1', stage: 'topics', state: 'failed', detail: '方案未完成', started: '2026-12-26T10:12:13Z' }

const usage = {
  requests: 3,
  followups: 2,
  exempt: 0,
  images: 0,
  pending: 1,
  tokens: 15,
  incomplete: true,
  unpriced: true,
  costs: { CNY: '0.3', USD: '0.1' },
  missing_details: true
}

const selected = { ...run, usage, states: { failed: 1 }, roles: [{ ...usage, role: 'topics' }] }

const report = {
  scope,
  day: '2026-12-26',
  version: 8,
  group: 'manual',
  run: selected,
  total: { ...usage, tokens: 65, requests: 5, exempt: 2 },
  stages: [
    {
      stage: 'research',
      states: { completed: 1 },
      usage: { ...usage, tokens: 50, requests: 2, followups: 1, exempt: 2, pending: 0 },
      roles: []
    },
    selected,
    { stage: 'content', states: { skipped: 1 }, usage: null, roles: [] }
  ]
}

afterEach(cleanup)

function view(read: () => Promise<unknown>, binding = scope, supports = true) {
  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/runs/')) {
      return read()
    }

    if (path.startsWith('/library/history')) {
      return { runs: [run], receipt_scope: supports ? binding : undefined }
    }

    return {}
  })

  const ctx = scopedContext({ rest } as unknown as PluginContext, owner, binding)

  return {
    rest,
    ui: (
      <MemoryRouter initialEntries={['/cron?record=job%3A1']}>
        <RecentRunsPage ctx={ctx} />
      </MemoryRouter>
    )
  }
}

it('在历史里按需核对本次任务与批次，费用按币种标注，不把跳过当成零成本完成', async () => {
  const { rest, ui } = view(async () => report)
  render(ui)
  const button = await screen.findByRole('button', { name: '核对执行与消耗' })
  expect(rest.mock.calls.some(([path]) => path.startsWith('/runs/'))).toBe(false)
  fireEvent.click(button)
  const here = within(await screen.findByRole('region', { name: '本次执行回执' }))
  expect(here.getByText(/已知 15 Token/)).toBeTruthy()
  expect(here.getByText(/0.3 CNY、0.1 USD/).textContent).toContain('费用待核对')
  expect(here.getByText(/待回执 1 次/)).toBeTruthy()
  const batch = within(screen.getByRole('region', { name: '同批次执行' }))
  expect(batch.getByText(/已知 65 Token/)).toBeTruthy()
  expect(batch.getByText(/信息采集/)).toBeTruthy()
  expect(batch.getByText(/跳过 1/)).toBeTruthy()
  expect(batch.getByText('未记录模型调用')).toBeTruthy()
  expect(batch.queryByText(/已知 0 Token/)).toBeNull()
  expect(rest).toHaveBeenCalledWith('/runs/job%3A1/receipts?business_id=tea&topic_id=green', { owner })
})

it('拒绝其他主题或其他运行的回执，支持重新核对', async () => {
  const requests = vi
    .fn()
    .mockResolvedValueOnce({ ...report, scope: { ...scope, topic_id: 'black' } })
    .mockResolvedValueOnce({ ...report, run: { ...selected, id: 'another' } })
    .mockResolvedValueOnce(report)

  render(view(requests).ui)

  for (let i = 0; i < 2; i++) {
    fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
    await screen.findByRole('alert')
    expect(screen.queryByText(/已知 15 Token/)).toBeNull()
  }

  fireEvent.click(screen.getByRole('button', { name: '核对执行与消耗' }))
  await screen.findByRole('region', { name: '本次执行回执' })
})

it('切换主题不展示迟到的消耗，旧版服务不显示入口', async () => {
  let finish!: (data: unknown) => void

  const late = new Promise(done => {
    finish = done
  })

  const first = view(() => late)
  const { rerender } = render(first.ui)
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
  const next = view(async () => report, { ...scope, topic_id: 'other' }, false)
  rerender(next.ui)
  await act(async () => {
    finish(report)
    await late
  })
  expect(screen.queryByText(/已知 15 Token/)).toBeNull()
  expect(screen.queryByRole('button', { name: '核对执行与消耗' })).toBeNull()
})

it('区分会话轮次、工具登记与未完成的读取，未知工具和错误不展示原文', async () => {
  const turn = {
    session: 1,
    number: 1,
    phase: null,
    role: 'topics',
    lane: 'text',
    input_chars: 43,
    output_fields: null,
    outcome: 'invalid_output',
    usage,
    tools: [
      { name: 'ops_source_read', calls: 2, issues: 1 },
      { name: 'ops_published', calls: 0, issues: 0 }
    ]
  }

  const hidden = {
    ...turn,
    number: 2,
    tool_limit: 0,
    tools: [{ name: 'private-tool', calls: 0, issues: 0 }],
    outcome: 'raw-secret'
  }

  const data = { ...report, run: { ...selected, turns: [turn, hidden], missing_turns: 1 } }
  render(view(async () => data).ui)
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
  fireEvent.click(await screen.findByText('专用助手会话 · 2 轮'))
  const rounds = within(screen.getByRole('region', { name: '专用助手回执' }))
  expect(rounds.getByText(/会话 1 · 第 2 轮/)).toBeTruthy()
  expect(rounds.getByText('返回格式不符')).toBeTruthy()
  expect(rounds.getByText('本轮仅生成结果，不执行工具。')).toBeTruthy()
  expect(rounds.getByText(/核对来源原文 · 调用 2 次，未完成 1 次/)).toBeTruthy()
  expect(rounds.getByText(/查阅已发布稿件 · 未调用/)).toBeTruthy()
  expect(rounds.getByText(/另有 1 轮缺少会话回执/)).toBeTruthy()
  expect(screen.queryByText(/private-tool|raw-secret/)).toBeNull()
})

it('在执行回执展示本次选题的依据、候选与复用数量', async () => {
  const output = { observations: 1, expected: 1, counts: { sources: 12, candidates: 5, reused: 3 }, scores: {} }
  render(view(async () => ({ ...report, run: { ...selected, output } })).ui)
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
  const section = within(await screen.findByRole('region', { name: '本次产出' }))
  expect(section.getByText('选题依据')).toBeTruthy()
  expect(section.getByText('12')).toBeTruthy()
  expect(section.getByText('5')).toBeTruthy()
  expect(section.getByText('复用候选')).toBeTruthy()
  expect(section.getByText('3')).toBeTruthy()
})

it('决策依据变化后显示停止原因和已发生的请求次数', async () => {
  const turn = {
    session: 1,
    number: 1,
    phase: null,
    role: 'decision',
    lane: 'text',
    input_chars: 1600,
    output_fields: null,
    outcome: 'evidence_changed',
    usage: { ...usage, requests: 1, followups: 0, pending: 0 },
    tools: [{ name: 'ops_source_read', calls: 1, issues: 1 }]
  }

  render(view(async () => ({ ...report, run: { ...selected, state: 'skipped', turns: [turn] } })).ui)
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
  fireEvent.click(await screen.findByText('专用助手会话 · 1 轮'))
  const rounds = within(screen.getByRole('region', { name: '专用助手回执' }))
  expect(rounds.getByText('决策依据已变化，保留原计划')).toBeTruthy()
  expect(rounds.getByText(/核对来源原文 · 调用 1 次，未完成 1 次/)).toBeTruthy()
  expect(rounds.getByText(/文字调用 1 次/)).toBeTruthy()
})

it('创作卡全部暂缓时显示实际可写零题，不把候选总数当作有效产出', async () => {
  const counts = { sources: 3, candidates: 5, reused: 5, writable: 0, manual_only: 1, needs_material: 2, needs_judgment: 1, skipped: 1 }
  const output = { observations: 1, expected: 1, counts, scores: {} }
  render(view(async () => ({ ...report, run: { ...selected, output } })).ui)
  fireEvent.click(await screen.findByRole('button', { name: '核对执行与消耗' }))
  const section = within(await screen.findByRole('region', { name: '本次产出' }))
  expect(section.getByText('候选合计').nextElementSibling?.textContent).toBe('5')
  expect(section.getByText('可自动写').nextElementSibling?.textContent).toBe('0')
  expect(section.getByText('待补素材').nextElementSibling?.textContent).toBe('2')
  expect(section.getByText('本轮跳过').nextElementSibling?.textContent).toBe('1')
  expect(section.queryByText('有效候选')).toBeNull()
  expect(section.getByText(/后续手选不会改写/)).toBeTruthy()
})
