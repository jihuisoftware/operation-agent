import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AccountCalendar } from './account-calendar'
import { TodayTasks } from './today-tasks'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

const daily = {
  version: 4, topic: '工程', day: '2026-11-27', goal: 2, completed: 1,
  window: ['08:00', '22:00'], enabled: true, open: true, can_run: true, waiting_topic: true,
  runs: [], queue: [], reasons: {}, scope: { business_id: 'b', topic_id: 't' },
  usage: { source: 5, source_limit: 50, model: 7, model_limit: 200, unit: 'Token' }
}

it('shows independent manuscript repairs in the daily execution history', async () => {
  const rest = vi.fn(async () => ({
    ...daily,
    runs: [{ stage: 'content_repair', slot: 'repair:article', state: 'needs_attention', detail: '封面仍需核对' }]
  }))

  render(<TodayTasks ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText('今日用量与最近执行结果'))
  expect(screen.getByText(/稿件审核修复/).textContent).toContain('封面仍需核对')
})

it('continues the displayed plan and keeps details expanded when its result refreshes', async () => {
  const guidance = { status: '', actions: [{ kind: 'continue', stage: 'content', detail: '写稿服务超时，可重试' }] }
  let retried = false

  const rest = vi.fn(async (path: string, _options?: unknown) => {
    if (path === '/plan/control') {
      retried = true

      return { detail: '已安排继续' }
    }

    return { ...daily, guidance: retried ? { status: '等待后台推进今日任务', actions: [] } : guidance }
  })

  render(<TodayTasks ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText('今日已成稿 1/2 篇')).toBeTruthy()
  const summary = screen.getByText('今日用量与最近执行结果')
  expect(summary.closest('details')?.open).toBe(false)
  fireEvent.click(summary)
  fireEvent.click(screen.getByRole('button', { name: '继续今日任务' }))
  expect(await screen.findByText('已安排继续')).toBeTruthy()
  expect(await screen.findByText('等待后台推进今日任务')).toBeTruthy()
  expect(summary.closest('details')?.open).toBe(true)
  expect(rest).toHaveBeenCalledWith('/plan/control', expect.objectContaining({
    body: { action: 'run', version: 4, request_id: expect.any(String) }
  }))
})

it('keeps secondary actions in their section and opens the displayed topic or account', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})

  const actions = [
    { kind: 'topics', stage: 'topics', detail: '需要补充选题' },
    { kind: 'login', stage: 'dm', detail: '登录后恢复收件' }
  ]

  const ctx = { rest: async () => ({ ...daily, guidance: { status: '', actions } }) } as unknown as PluginContext
  const view = render(<TodayTasks ctx={ctx} />)
  const primary = await screen.findByRole('button', { name: '去选题' })
  expect(within(primary.closest('header')!).getAllByRole('button')).toHaveLength(1)
  fireEvent.click(primary)
  expect(navigate).toHaveBeenLastCalledWith('/content?tab=topics&business_id=b&topic_id=t')
  expect(screen.getByRole('button', { name: '去登录' }).closest('header')).toBeNull()

  const next = { ...daily, topic: '另一主题', scope: { business_id: 'b2', topic_id: 't2' },
    guidance: { status: '正在自动选题', actions: actions.slice(1) } }

  view.rerender(<TodayTasks ctx={{ rest: async () => next } as unknown as PluginContext} key="t2" />)
  await screen.findByText(/另一主题/)
  const login = screen.getByRole('button', { name: '去登录' })
  expect(login.closest('header')).toBeTruthy()
  fireEvent.click(login)
  expect(navigate).toHaveBeenLastCalledWith('/accounts?business_id=b2&topic_id=t2')
})

it('keeps the existing continue operation for gateways without daily guidance', async () => {
  render(<TodayTasks ctx={{ rest: async () => daily } as unknown as PluginContext} />)
  expect(await screen.findByRole('button', { name: '继续今日任务' })).toBeTruthy()
  expect(screen.getByText('等待新选题或资料')).toBeTruthy()
})

it('shows the saved account delay in its matching unit', async () => {
  const calendar = { account: 'a', revision: 2, mode: 'delay', delay_minutes: 120, limit: 1, timezone: 'Asia/Shanghai', slots: [] }
  render(<AccountCalendar ctx={{ rest: async () => calendar } as unknown as PluginContext} />)
  expect(await screen.findByLabelText('审核通过后延迟')).toHaveProperty('value', '2')
  expect(screen.getByLabelText('延迟单位')).toHaveProperty('value', 'hour')
})

it('displays the shared budget day and sends the observed account binding back on save', async () => {
  const current = { account: 'slot', revision: 4, mode: 'delay', delay_minutes: 5, limit: 3, timezone: 'Asia/Shanghai',
    slots: [], binding: 'publish-principal:test', shared_principal: true, used: 2, budget_day: '2026-12-19' }

  const rest = vi.fn(async (_path: string, _options?: unknown) => current)
  render(<AccountCalendar ctx={{ rest } as unknown as PluginContext} />)
  await screen.findByText(/2026-12-19 已占用 2 个发布名额/)
  expect(screen.getByText(/同一小红书账号/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '保存账号排期' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/account/publication-calendar', {
    method: 'PUT', body: expect.objectContaining({ account: 'slot', binding: current.binding, revision: 4 })
  }))
})

it('offers only delay scheduling and replaces a legacy fixed calendar on save', async () => {
  const calendar = { account: 'a', revision: 3, mode: 'fixed', delay_minutes: 60, limit: 2, timezone: 'Asia/Shanghai', slots: ['10:00'] }
  const rest = vi.fn(async (_path: string, _options?: unknown) => calendar)
  render(<AccountCalendar ctx={{ rest } as unknown as PluginContext} />)
  await screen.findByText('排期方式')
  expect(screen.queryByRole('option', { name: '固定发布时间' })).toBeNull()
  expect(screen.queryByLabelText('每日发布时段')).toBeNull()
  expect(screen.getByRole('spinbutton', { name: '审核通过后延迟' })).toHaveProperty('value', '5')
  expect(screen.getByRole('combobox', { name: '延迟单位' })).toHaveProperty('value', 'minute')
  fireEvent.click(screen.getByRole('button', { name: '保存账号排期' }))
  await waitFor(() =>
    expect(rest).toHaveBeenCalledWith('/account/publication-calendar', {
      method: 'PUT',
      body: {
        account: 'a',
        revision: 3,
        mode: 'delay',
        timezone: 'Asia/Shanghai',
        limit: 2,
        slots: ['10:00'],
        delay_minutes: 5
      }
    })
  )
})

it('opens one counted manuscript directly and keeps a missing historical manuscript visible', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const manuscripts = [{ root_id: 'root', content_id: 'latest', title: '指南修订版' }]
  const ctx = { rest: async () => ({ ...daily, manuscripts }) } as unknown as PluginContext
  const view = render(<TodayTasks ctx={ctx} />)
  fireEvent.click(await screen.findByRole('button', { name: '查看今日稿件' }))
  expect(navigate).toHaveBeenCalledWith('/content?tab=drafts&record=latest&business_id=b&topic_id=t')

  const many = { rest: async () => ({ ...daily, completed: 2, manuscripts: [
    ...manuscripts, { root_id: 'old', content_id: null, title: '旧稿' }
  ] }) } as unknown as PluginContext

  view.rerender(<TodayTasks ctx={many} />)
  await screen.findByText('今日已成稿 2/2 篇')
  fireEvent.click(screen.getByText('查看今日稿件'))
  expect(screen.getByRole('button', { name: '指南修订版' })).toBeTruthy()
  expect(screen.getByText('旧稿 · 仅有历史成稿记录')).toBeTruthy()
})

it('submits only the identified upstream failure for a targeted retry', async () => {
  const action = { kind: 'retry_organize', stage:'organize', failed_id:'failed-run', day:daily.day, detail:'选题等待资料整理' }

  const rest = vi.fn(async (path: string) => path === '/plan/control' ? {detail:'已安排重试'} :
    {...daily, guidance:{status:action.detail, actions:[action]}})

  render(<TodayTasks ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', {name:'重试资料整理'}))
  await screen.findByText('已安排重试')
  expect(rest).toHaveBeenCalledWith('/plan/control',expect.objectContaining({
    body:expect.objectContaining({action:'retry_organize',version:daily.version,day:daily.day,failed_id:'failed-run'})
  }))
})
