import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { RecentRunsPage } from './recent-runs-page'
import { scopedContext } from './workspace-state'

afterEach(cleanup)

it('sends outstanding imported replies to the transfer ledger rather than missing original messages', async () => {
  const {host} = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host,'navigate').mockImplementation(() => {})
  const scope = {business_id:'b',topic_id:'t'}
  const pending = {total:0,untimed:0,oldest:null}
  const activity = {involved:0,assigned:0,requested:0,displayed:0,returned:0,reported:0,verified:0,input_verified:0,held:0}

  const rest = vi.fn(async (path:string) => path.startsWith('/execution-quality') ? {
    ...scope,day:'2026-12-20',as_of:'2026-12-20T04:00:00Z',groups:[],pending,
    phone_replies:{activity,pending,transferred:2}
  } : {runs:[]})

  const ctx = scopedContext({rest} as unknown as PluginContext,{connectionId:'local',profile:'work'},scope)

  try {
    render(<MemoryRouter><RecentRunsPage ctx={ctx}/></MemoryRouter>)
    fireEvent.click(screen.getByText('动作结果与核对时延'))
    await screen.findByText(/迁移的手机回复待核对 2 条/)
    expect(screen.queryByRole('button',{name:'查看接手最久的评论'})).toBeNull()
    fireEvent.click(screen.getByRole('button',{name:'打开业务与主题'}))
    expect(navigate).toHaveBeenCalledWith('/operations/workspaces')
  } finally {navigate.mockRestore()}
})

it('keeps phone confirmations separate and opens the oldest active assignment in its own topic', async () => {
  const { host } = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const scope = { business_id: 'b', topic_id: 't' }

  const rest = vi.fn(async (path: string) => path.startsWith('/execution-quality') ? {
    ...scope, day:'2026-12-20', as_of:'2026-12-20T04:00:00Z', groups:[],
    pending:{total:0,untimed:0,oldest:null},
    phone_replies:{
      activity:{involved:4,assigned:3,requested:3,displayed:2,verified:2,input_verified:1,reported:1,returned:0,held:1},
      pending:{total:2,untimed:0,oldest:{id:'old&1',seconds:300}}
    }
  } : {runs:[]})

  const ctx = scopedContext({rest} as unknown as PluginContext,{connectionId:'local',profile:'work'},scope)

  try {
    render(<MemoryRouter><RecentRunsPage ctx={ctx}/></MemoryRouter>)
    fireEvent.click(screen.getByText('动作结果与核对时延'))
    await screen.findByText(/网页核实 2 条/)
    expect(screen.getByText(/其中按手机输入核实 1 条/)).toBeTruthy()
    expect(screen.getByText(/人工登记 1 条/)).toBeTruthy()
    expect(screen.getByText(/当前仍由手机接手 2 条/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button',{name:'查看接手最久的评论'}))
    expect(navigate).toHaveBeenCalledWith('/interactions?tab=messages&record=old%261&business_id=b&topic_id=t')
    expect(rest.mock.calls.every(([path]) => path.startsWith('/execution-quality') || path.startsWith('/library/'))).toBe(true)
  } finally { navigate.mockRestore() }
})

it('shows due slots before any claim and opens only the oldest waiting manuscript in its topic', async () => {
  const { host } = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const scope = { business_id: 'b', topic_id: 't' }

  const rest = vi.fn(async (path: string) => path.startsWith('/execution-quality') ? {
    ...scope, day: '2026-12-20', as_of: '2026-12-20T04:00:00Z', groups: [],
    pending: { total: 0, untimed: 0, oldest: null },
    scheduled_publications: {
      total: 3, admitted: 0, not_admitted: 3, confirmed: 0, all_ratio: 0, admitted_ratio: null,
      offline: 1, blocked: 1, cancelled: 1, rescheduled: 1, waiting: 0, queued: 0, executing: 0,
      takeover: 0, safety: 0, capacity: 0, failed: 0, submitted: 0, unknown: 0, missing: 0,
      content_pending: 0, not_found: 0, oldest: { id: 'draft/a&b', at: '2026-12-20T01:00:00Z', reason: 'offline' }
    }
  } : { runs: [] })

  const ctx = scopedContext({ rest } as unknown as PluginContext, { connectionId: 'local', profile: 'work' }, scope)

  try {
    render(<MemoryRouter><RecentRunsPage ctx={ctx} /></MemoryRouter>)
    fireEvent.click(screen.getByText('动作结果与核对时延'))
    expect(await screen.findByText(/到期 3 项 · 未入队 3 项/)).toBeTruthy()
    expect(screen.getByText(/全部到期确认率 0%/)).toBeTruthy()
    expect(screen.getByText(/入队后确认率 暂无样本/)).toBeTruthy()
    expect(screen.getByText(/执行器离线/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '查看原稿' }))
    expect(navigate).toHaveBeenCalledWith('/content?tab=drafts&record=draft%2Fa%26b&business_id=b&topic_id=t')
    expect(rest.mock.calls.every(([path]) => path.startsWith('/execution-quality') || path.startsWith('/library/'))).toBe(true)
  } finally {
    navigate.mockRestore()
  }
})

it('separates notification steps from publications and opens the original message for review', async () => {
  const { host } = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const scope = { business_id: 'b', topic_id: 't' }

  const rest = vi.fn(async (path: string) => path.startsWith('/execution-quality') ? {
    ...scope, day: '2026-12-20', as_of: '2026-12-20T04:00:00Z', groups: [],
    pending: { total: 0, untimed: 0, oldest: null },
    notifications: {
      pending: { total: 1, untimed: 0, oldest: { id: 'm/a', seconds: 180 } },
      groups: [{
        platform: 'zhihu', step: 'like', requested: 2, claimed: 2, attempts: 3, checks: 1, pending: 1,
        success_ratio: .5, confirmed: 1, verified_by_check: 1, absent: 0, blocked: 0, queued: 0, executing: 0, cancelled: 0
      }]
    }
  } : { runs: [] })

  const ctx = scopedContext({ rest } as unknown as PluginContext, { connectionId: 'local', profile: 'work' }, scope)

  try {
    render(<MemoryRouter><RecentRunsPage ctx={ctx} /></MemoryRouter>)
    fireEvent.click(screen.getByText('动作结果与核对时延'))
    fireEvent.click(await screen.findByText('知乎 · 点赞'))
    expect(screen.getByText(/2 项批准动作，发起执行 3 次，只读核对 1 次/)).toBeTruthy()
    expect(screen.getByText(/其中核对后确认 1 项/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '核对原通知' }))
    expect(navigate).toHaveBeenCalledWith('/interactions?tab=messages&record=m%2Fa&business_id=b&topic_id=t')
    expect(rest.mock.calls.every(([path]) => path.startsWith('/execution-quality') || path.startsWith('/library/'))).toBe(true)
  } finally {
    navigate.mockRestore()
  }
})

it('loads quality on demand and opens the oldest unresolved action in its own topic', async () => {
  const { host } = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const scope = { business_id: 'b', topic_id: 't' }
  const owner = { connectionId: 'local', profile: 'work' }

  const group = {
    kind: 'publish', platform: 'xiaohongshu', total: 3, confirmed: 1, claimed: 2, confirmed_claimed: 1,
    unresolved: 1, submitted: 1, unknown: 0, success_ratio: 0.5, unresolved_ratio: 1 / 3,
    checks: 1, first_check_median_seconds: 90, queued: 0, executing: 0, cancelled: 1, blocked: 0, failed: 0,
    takeover: 0, not_found: 0, content_pending: 0, manual: 0, page: 0, late: 1, direct: 0
  }

  const rest = vi.fn(async (path: string) => path.startsWith('/execution-quality') ? {
    ...scope, day: '2026-12-20', as_of: '2026-12-20T02:00:00Z', groups: [group],
    pending: { total: 2, untimed: 1, oldest: { id: 'a&x', seconds: 7200 } }
  } : { runs: [] })

  const ctx = scopedContext({ rest } as unknown as PluginContext, owner, scope)

  try {
    render(<MemoryRouter><RecentRunsPage ctx={ctx} /></MemoryRouter>)
    const summary = screen.getByText('动作结果与核对时延')
    expect(rest.mock.calls.every(([path]) => path.startsWith('/library/'))).toBe(true)
    fireEvent.click(summary)
    await screen.findByText('小红书 · 图文发布')
    expect(screen.getByText('1 / 2（50%）')).toBeTruthy()
    expect(screen.getByText('1 / 3（33.3%）')).toBeTruthy()
    expect(screen.getByText(/迟到回执 1/)).toBeTruthy()
    expect(screen.getByText(/1 条缺少起始时间/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '查看等待最久的记录' }))
    expect(navigate).toHaveBeenCalledWith('/cron?tab=history&historyView=operations.unverified&record=a%26x&business_id=b&topic_id=t')
    fireEvent.change(screen.getByLabelText('动作日期'), { target: { value: '2026-12-19' } })
    expect(rest).toHaveBeenLastCalledWith('/execution-quality?day=2026-12-19&business_id=b&topic_id=t', { owner })
  } finally {
    navigate.mockRestore()
  }
})

it('opens a saved failure, then browses the current topic’s latest and older executions', async () => {
  const failure = { id: 'run:1', stage: 'research', state: 'failed', started: '2026-12-06T12:00:00Z', detail: '采集失败：database is locked' }
  const older = { ...failure, id: 'older', state: 'completed', started: '2026-12-05T10:00:00Z', detail: '已保存两条来源' }
  const scope = { business_id: 'b', topic_id: 't' }
  const owner = { connectionId: 'local', profile: 'work' }

  const rest = vi.fn(async (path: string) => {
    const query = new URLSearchParams(path.split('?')[1])

    if (query.get('record')) {return { runs: [failure] }}

    return query.get('before') === '50' ? { runs: [older] } : { runs: [failure], next: '50' }
  })

  const ctx = scopedContext({ rest } as unknown as PluginContext, owner, scope)
  render(<MemoryRouter initialEntries={['/cron?tab=recent&record=run%3A1&business_id=b&topic_id=t']}><RecentRunsPage ctx={ctx} /></MemoryRouter>)
  const detail = await screen.findByText(failure.detail)
  expect(detail.closest('details')?.open).toBe(true)
  expect(rest).toHaveBeenCalledWith('/library/history?before=0&filter=&record=run%3A1&business_id=b&topic_id=t', { owner })
  fireEvent.click(screen.getByText('查看全部执行记录'))
  fireEvent.click(await screen.findByText('更早记录'))
  const past = await screen.findByText(older.detail)
  expect(past.closest('details')?.querySelector('time')?.dateTime).toBe(older.started)
  fireEvent.click(screen.getByText('返回最新'))
  expect(await screen.findByText(failure.detail)).toBeTruthy()
})
