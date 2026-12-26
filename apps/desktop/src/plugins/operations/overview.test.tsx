import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { $loginRequest, $loginStatusRevision, $loginWorker, $loginWorkers, loginOwnerKey } from './login-state'
import { OwnedOverview } from './overview'
import type { OverviewData } from './overview-data'

const owner = { connectionId: 'local', profile: 'work' }

const data: OverviewData = {
  day: '2026-11-01',
  timezone: 'Asia/Shanghai',
  updated_at: '2026-11-01T02:00:00+00:00',
  version: 2,
  topic: '个人运营',
  goal: '积累可信资料',
  enabled: true,
  paused: false,
  online: true,
  counts: { sources: 126, sources_read: 125, content: 1, topics: 3, published: 0, interactions: 0, model_calls: 1 },
  pending: { unverified: 1, failed_today: 0, inbox: 0, content: 1 },
  runs: [
    {
      id: 'r',
      stage: 'research',
      state: 'completed',
      detail: '新增 126 条来源',
      started: '2026-11-01T01:00:00+00:00',
      ended: null
    }
  ],
  publications: [],
  report: null,
  schedule: [],
  platforms: []
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  $loginRequest.set(null)
  $loginStatusRevision.set(0)
  $loginWorker.set(null)
  $loginWorkers.set({})
})

it('shows ledger outcomes, expandable progress and links to the relevant management section', async () => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/quick-start') {
      return { run: null, steps: [] }
    }

    if (path.startsWith('/usage/summary?')) {
      return { totals: {}, groups: { topic: [] }, trend: [], until: 0 }
    }

    return data
  })

  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  expect(await screen.findByText('个人运营')).toBeTruthy()
  expect(screen.getByText('126')).toBeTruthy()
  expect(screen.getByText('今日日报尚未生成')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看模型调用' }))
  expect(navigate).toHaveBeenCalledWith('/token-usage')
  expect(screen.getByText('新增 126 条来源').closest('details')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看候选选题' }))
  expect(navigate).toHaveBeenCalledWith('/content?tab=topics')
  expect(rest).toHaveBeenCalledWith('/overview', expect.objectContaining({ owner }))
  expect(rest.mock.calls.filter(([path]) => path === '/overview')).toHaveLength(1)
})

it('shows the recorded role breakdown, additional calls and exempt portion without suggesting they are free', async () => {
  const snapshot = { ...data, counts: { ...data.counts, model_calls: 6 },
    model_activity: { roles: { research: 3, decision: 2, other: 1 }, followups: 3, exempt: 3 } }

  const rest = vi.fn(async (path: string) => path === '/overview' ? snapshot : null)
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('今日模型调用明细'))
  expect(screen.getByText(/信息采集 · 3 次/)).toBeTruthy()
  expect(screen.getByText(/运营决策 · 2 次/)).toBeTruthy()
  expect(screen.getByText(/追加请求 3 次/)).toBeTruthy()
  expect(screen.getByText(/不占日常额度 3 次/).textContent).toContain('收费')
})

it('opens the exact formal report for the displayed workspace', async () => {
  const report = { id: 'report:2026-11-01', day: data.day, created: data.updated_at, headline: '完成 1 篇新稿' }
  const scope = { business_id: 'b', topic_id: 't' }
  const rest = vi.fn(async () => ({ ...data, scope, report }))
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  expect(await screen.findByText('完成 1 篇新稿')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看今日日报' }))
  expect(navigate).toHaveBeenCalledWith('/overview?tab=reports&record=report%3A2026-11-01&business_id=b&topic_id=t')
})

it('ignores a late response from a departed Profile and keeps a visible stale-data error on refresh failure', async () => {
  let resolveOld!: (value: OverviewData) => void

  const replies = vi
    .fn()
    .mockImplementationOnce(
      () =>
        new Promise<OverviewData>(resolve => {
          resolveOld = resolve
        })
    )
    .mockResolvedValueOnce({ ...data, topic: '另一份配置' })
    .mockRejectedValueOnce(new Error('暂时离线'))

  const rest = vi.fn((path: string, _options?: { owner?: unknown }) =>
    path === '/quick-start'
      ? Promise.resolve({ run: null, steps: [] })
      : path === '/workspaces/summary'
        ? Promise.resolve({ items: [] })
        : path.startsWith('/usage/summary?')
          ? Promise.resolve({ totals: {}, groups: { topic: [] }, trend: [], until: 0 })
          : replies()
  )

  const ctx = { rest } as unknown as PluginContext
  const view = render(<OwnedOverview ctx={ctx} key="old" owner={owner} />)
  const nextOwner = { ...owner, profile: 'other' }
  view.rerender(<OwnedOverview ctx={ctx} key="other" owner={nextOwner} />)
  expect(await screen.findByText('另一份配置')).toBeTruthy()
  await act(async () => resolveOld(data))
  expect(screen.queryByText('个人运营')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '刷新' }))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('暂时离线'))
  expect(screen.getByText('另一份配置')).toBeTruthy()
  expect(rest.mock.calls.filter(([path]) => path === '/overview')[1][1]?.owner).toEqual(nextOwner)
})

it('offers platform reauthorization directly from the overview', async () => {
  const platform = {
    id: 'xiaohongshu',
    name: '小红书',
    url: 'https://www.xiaohongshu.com/explore',
    state: 'logged_out' as const,
    observed_state: null,
    checked_at: null,
    account_id: '',
    reason: '页面明确要求重新登录，请处理后再执行任务。'
  }

  let overview: OverviewData = { ...data, platforms: [platform], platform_worker_online: true }
  $loginWorkers.set({ [loginOwnerKey(owner)]: 'window' })

  const rest = vi.fn(async (path: string) => {
    if (path === '/quick-start') { return { run: null, steps: [] } }

    if (path === '/workspaces/summary') { return { items: [] } }

    if (path.startsWith('/usage/summary?')) { return { totals: {}, groups: { topic: [] }, trend: [], until: 0 } }

    return overview
  })

  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByRole('button', { name: '小红书重新授权' }))
  expect($loginRequest.get()).toMatchObject({ owner, platform: 'xiaohongshu', url: platform.url })
  overview = { ...overview, platforms: [{ ...platform, state: 'logged_in', account_id: 'me' }] }
  await act(async () => { $loginStatusRevision.set($loginStatusRevision.get() + 1) })
  expect(await screen.findByText('已登录')).toBeTruthy()
  expect(screen.queryByText('已退出或过期')).toBeNull()
})

it('opens each attention filter with the scope and operating day of its count', async () => {
  const rest = vi.fn(async () => ({ ...data, scope: { business_id: 'business', topic_id: 'topic' } }))
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)

  for (const [label, target] of [
    ['结果待核对', '/cron?tab=history&historyView=operations.unverified'],
    ['消息待人工', '/interactions?tab=messages&state=attention'],
    ['内容待完善', '/content?tab=needs_work'],
    ['今日失败任务', '/cron?tab=history&historyView=operations.failed&day=2026-11-01']
  ]) {
    fireEvent.click(await screen.findByRole('button', { name: '处理' + label }))
    expect(navigate).toHaveBeenLastCalledWith(target + '&business_id=business&topic_id=topic')
  }
})

it('opens the existing empty topic from quick start without creating another workspace', async () => {
  const scope = { business_id: 'first-business', topic_id: 'first-topic' }
  const rest = vi.fn(async (path: string) => path === '/workspaces/summary' ? { items: [] } : { ...data, topic: '', scope })
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByRole('button', { name: /快速开始/ }))
  expect(navigate).toHaveBeenCalledWith('/operations/workspaces?view=plan&business_id=first-business&topic_id=first-topic')
  expect(rest.mock.calls.some(([path]) => path === '/workspaces' || path === '/quick-start')).toBe(false)
})

it('opens recent executions for the displayed topic or the selected stage run', async () => {
  const scope = { business_id: 'b', topic_id: 't' }
  const runs = ['run:1', 'run:2', 'run:3', 'run:4'].map(id => ({ ...data.runs[0], id }))
  const rest = vi.fn(async () => ({ ...data, scope, runs }))
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)

  for (const label of ['查看最近执行详情', '更多执行记录']) {
    fireEvent.click(await screen.findByRole('button', { name: label }))
    expect(navigate).toHaveBeenLastCalledWith('/cron?tab=recent&business_id=b&topic_id=t')
  }

  const summary = within(screen.getByRole('region', { name: '最近执行' })).getAllByText('信息采集')[1].closest('summary')!
  fireEvent.click(summary)
  fireEvent.click(within(summary.closest('details')!).getByRole('button', { name: '完整执行记录' }))
  expect(navigate).toHaveBeenLastCalledWith('/cron?tab=recent&record=run%3A2&business_id=b&topic_id=t')
})
