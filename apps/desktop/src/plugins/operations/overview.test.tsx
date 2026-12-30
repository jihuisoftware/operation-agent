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
  const summary=await screen.findByRole('region',{name:'业务运行汇总'})
  const topic=await screen.findByText('个人运营')
  expect(summary.compareDocumentPosition(topic) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(within(summary).getByRole('button',{name:'当前业务'}).getAttribute('aria-pressed')).toBe('true')

  expect(screen.getByText('126')).toBeTruthy()
  expect(screen.getByText('今日日报尚未生成')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看模型调用' }))
  expect(navigate).toHaveBeenCalledWith('/token-usage')
  expect(screen.getByText('新增 126 条来源').closest('details')).toBeNull()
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
  expect(screen.queryByRole('button', { name: '核对各用途消耗' })).toBeNull()
  expect(screen.getByText(/运营决策 · 2 次/)).toBeTruthy()
  expect(screen.getByText(/追加请求 3 次/)).toBeTruthy()
  expect(screen.getByText(/不占日常额度 3 次/).textContent).toContain('收费')
})

it('loads costs only on request and keeps partial spend separate from known zero', async () => {
  const scope = { business_id: 'b', topic_id: 't' }

  const snapshot = { ...data, scope, supports_model_usage: true,
    model_activity: { roles: { research: 3, decision: 1 }, followups: 2, exempt: 3 } }

  const report = { day: data.day, scope, items: [
    { role: 'research', tokens: 120, costs: { CNY: '0.5', USD: '0.12' }, unpriced: true, incomplete: true },
    { role: 'decision', tokens: 0, costs: { CNY: '0' }, unpriced: false, incomplete: false },
    { role: 'other', tokens: null, costs: {}, unpriced: true, incomplete: true }
  ] }

  const rest = vi.fn(async (path: string) => path === '/overview' ? snapshot : path.startsWith('/overview/model-usage') ? report : null)
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('今日模型调用明细'))
  expect(rest.mock.calls.filter(([path]) => path.startsWith('/overview/model-usage'))).toHaveLength(0)
  fireEvent.click(screen.getByRole('button', { name: '核对各用途消耗' }))
  const panel = within(await screen.findByRole('region', { name: '模型消耗核对' }))
  expect(panel.getByText(/120 Token/).textContent).toContain('用量待核对')
  expect(panel.getByText(/0.5 CNY/).textContent).toContain('0.12 USD')
  expect(panel.getByText(/0.5 CNY/).textContent).toContain('费用待核对')
  expect(panel.getByText('已知 0 Token')).toBeTruthy()
  expect(panel.getByText('已知费用 0 CNY')).toBeTruthy()
  expect(panel.getByText('用量待核对')).toBeTruthy()
  expect(panel.getByText('费用待核对')).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/overview/model-usage?day=' + data.day, expect.objectContaining({owner}))
})

it('rejects a receipt for another topic and never displays its amounts', async () => {
  const scope = { business_id: 'b', topic_id: 't' }

  const snapshot = { ...data, scope, supports_model_usage: true,
    model_activity: { roles: { topics: 1 }, followups: 0, exempt: 0 } }

  const report = { day: data.day, scope: { ...scope, topic_id: 'other' },
    items: [{ role: 'topics', tokens: 888, costs: { USD: '17' }, unpriced: false, incomplete: false }] }

  const rest = vi.fn(async (path: string) => path === '/overview' ? snapshot : path.startsWith('/overview/model-usage') ? report : null)
  render(<OwnedOverview ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('今日模型调用明细'))
  fireEvent.click(screen.getByRole('button', { name: '核对各用途消耗' }))
  await screen.findByText(/消耗记录与当前主题或日期不符/)
  expect(screen.queryByText(/888|17 USD/)).toBeNull()
})

it('drops a delayed cost response after switching to another topic', async () => {
  let finish!: (result: unknown) => void
  const pending = new Promise(resolve => { finish = resolve })
  const scope = { business_id: 'b', topic_id: 't' }

  const source = { ...data, scope, supports_model_usage: true,
    model_activity: { roles: { content: 1 }, followups: 0, exempt: 0 } }

  const original = { rest: async (path: string) => {
    if (path.startsWith('/overview/model-usage')) {return pending}

    return path === '/overview' ? source : null
  } } as unknown as PluginContext

  const next = { ...source, topic: '餐饮', scope: { ...scope, topic_id: 'another' } }
  const target = { rest: async (path: string) => path === '/overview' ? next : null } as unknown as PluginContext
  const { rerender } = render(<OwnedOverview ctx={original} owner={owner} />)
  fireEvent.click(await screen.findByText('今日模型调用明细'))
  fireEvent.click(screen.getByRole('button', { name: '核对各用途消耗' }))
  rerender(<OwnedOverview ctx={target} owner={owner} />)
  await screen.findByText('餐饮')
  await act(async () => finish({ day: data.day, scope,
    items: [{ role: 'content', tokens: 998, costs: { CNY: '18' }, incomplete: false, unpriced: false }] }))
  expect(screen.queryByText(/998|18 CNY/)).toBeNull()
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
  expect(navigate).toHaveBeenCalledWith('/operator?view=settings&business_id=first-business&topic_id=first-topic')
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

  const summary = within(screen.getByRole('region', { name: '最近执行' })).getAllByText('信息采集')[1].closest('article')!
  fireEvent.click(within(summary).getByRole('button', { name: '完整执行记录' }))
  expect(navigate).toHaveBeenLastCalledWith('/cron?tab=recent&record=run%3A2&business_id=b&topic_id=t')
})
