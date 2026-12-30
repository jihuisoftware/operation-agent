import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { DailyWork } from './daily-work'
import { catalog } from './plan-fixtures'
import { SectionPage } from './section-page'
import { $pendingLeave } from './workspace-navigation'
import { WorkspaceNavigationGuard } from './workspace-navigation-guard'
import { $workspaces, ownerKey, type WorkspaceCatalog } from './workspace-state'

const scope = { business_id: 'shop', topic_id: 'cafe' }

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.setPointerCapture ??= () => undefined
  Element.prototype.releasePointerCapture ??= () => undefined
  Element.prototype.scrollIntoView ??= () => undefined
})

afterEach(() => {
  cleanup()
  $workspaces.set({})
  $pendingLeave.set(null)
  vi.restoreAllMocks()
})

function start(path: string) {
  const owner = host.state.requestOwner.get()
  $workspaces.set({
    [ownerKey(owner)]: {
      selected: scope,
      catalog: {
        businesses: [{ id: 'shop', name: '咖啡', account: 'a', category: '', archived: 0, paused: 0 }],
        topics: [{ id: 'cafe', business_id: 'shop', name: '咖啡日常', archived: 0 }],
        current_business_id: 'shop',
        accounts: [],
        pull_platforms: []
      } satisfies WorkspaceCatalog
    }
  })

  const rest = vi.fn(async (url: string, _options?: unknown) => {
    if (url.startsWith('/blueprints/preview')) {
      return { changes: [], blocking: [], readiness: {} }
    }

    if (url.startsWith('/blueprints')) {
      return { ...catalog('咖啡日常'), model_ready: true }
    }

    if (url.startsWith('/operator/agenda')) {
      return {
        topic: '咖啡日常',
        days: ['2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02', '2027-01-03'],
        today: '2026-12-30',
        tasks: [],
        runs: [],
        releases: [],
        modules: [],
        enabled: true,
        window: ['08:00', '18:00']
      }
    }

    if (url.startsWith('/operator')) {
      return {
        active: true,
        browse: false,
        tasks: [],
        experiences: [],
        reports: [],
        drafts: [],
        stops: [],
        candidates: []
      }
    }

    return { items: [], content: [], actions: [], compact: true, total: 0, platforms: [] }
  })

  const ctx = { rest } as unknown as PluginContext

  function Location() {
    return <output aria-label="当前页">{useLocation().search}</output>
  }

  render(
    <MemoryRouter initialEntries={[path + '&business_id=shop&topic_id=cafe']}>
      {path.startsWith('/operator') ? <DailyWork ctx={ctx} /> : <SectionPage ctx={ctx} section="content" />}
      <WorkspaceNavigationGuard />
      <Location />
    </MemoryRouter>
  )

  return rest
}

it('没有任务时可直接设置计划，切换页签前保护尚未保存的时间修改', async () => {
  const rest = start('/operator?view=plan')
  fireEvent.click(await screen.findByRole('button', { name: '每日计划' }))
  expect(screen.getByRole('button', { name: '每日计划' }).getAttribute('aria-pressed')).toBe('true')
  const startTime = await screen.findByLabelText('运营开始时间')
  fireEvent.change(startTime, { target: { value: '10:30' } })
  fireEvent.click(screen.getByRole('button', { name: '今日日程' }))
  await screen.findByRole('dialog')
  expect(screen.getByLabelText('当前页').textContent).toContain('view=settings')
  expect(screen.getByLabelText<HTMLInputElement>('运营开始时间').value).toBe('10:30')
  expect(rest.mock.calls.some(([url]) => url.startsWith('/quick-start'))).toBe(false)
})

it('内容页试写沿用当前主题，返回作品不会发起生成或发布', async () => {
  const rest = start('/content?tab=all')
  fireEvent.click(screen.getByRole('button', { name: 'AI 试写' }))
  fireEvent.change(await screen.findByLabelText('想写什么？'), { target: { value: '咖啡豆怎么选' } })
  const query = new URLSearchParams(screen.getByLabelText('当前页').textContent!)
  expect(Object.fromEntries(query)).toEqual({ ...scope, tab: 'trial' })
  fireEvent.click(screen.getByRole('button', { name: '返回全部作品' }))
  await waitFor(() => expect(screen.getByLabelText('当前页').textContent).toContain('tab=all'))
  expect(rest.mock.calls.some(([url]) => url.includes('try-writing') || url.includes('publish'))).toBe(false)
})

it('从计划进入执行记录，保留当前业务和主题', async () => {
  const go = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  start('/operator?view=plan')
  await screen.findByText('当天暂无执行记录。')
  fireEvent.click(screen.getByRole('button', { name: '工作日历' }))
  fireEvent.click(await screen.findByRole('button', { name: '执行记录' }))
  expect(go).toHaveBeenCalledWith('/cron?tab=recent&business_id=shop&topic_id=cafe')
})

it('正在运行的计划不再提示重复启用，修改后可以直接保存', async () => {
  const current = catalog('日常分享')
  current.policy.enabled = true
  current.policy.modules.content = true

  const rest = vi.fn(async (path: string) =>
    path.startsWith('/blueprints/preview') ? { changes: [], blocking: [] } : current
  )

  render(
    <MemoryRouter initialEntries={['/operator?view=settings']}>
      <DailyWork ctx={{ rest } as unknown as PluginContext} />
    </MemoryRouter>
  )
  await screen.findByText('已启用')
  expect(screen.queryByRole('button', { name: '保存并启用每日运营' })).toBeNull()
  fireEvent.change(screen.getByLabelText('每日新稿目标（篇）'), { target: { value: '4' } })
  await waitFor(() => expect(screen.getByRole<HTMLButtonElement>('button', { name: '保存设置' }).disabled).toBe(false))
  expect(rest.mock.calls.some(([path]) => path.includes('quick-start'))).toBe(false)
})

it('按时间展示每个平台的通知结果，重收只请求失败的平台，历史里不出现操作', async () => {
  const rest = vi.fn(async (path: string, _options?: unknown) => {
    if (path === '/messages/sync-notifications') {
      return { reply: 1 }
    }

    return {
      topic: '咖啡日常',
      days: ['2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02', '2027-01-03'],
      today: '2026-12-30',
      enabled: true,
      configured: true,
      modules: ['dm'],
      tasks: [],
      window: ['08:00', '18:00'],
      releases: [
        { id: 'one', day: '2026-12-30', time: '18:00', title: '今日发稿' },
        { id: 'two', day: '2026-12-31', time: '11:00', title: '明日发稿' }
      ],
      runs: [
        {
          id: 'dm',
          day: '2026-12-30',
          stage: 'dm',
          state: 'paused',
          time: '09:29',
          detail: 'Error invoking remote method',
          receipts: [
            { platform: 'xiaohongshu', count: 53 },
            { platform: 'zhihu', count: null, error: '网页导航失败 Error invoking remote method' }
          ]
        },
        {
          id: 'topics',
          day: '2026-12-30',
          stage: 'topics',
          state: 'skipped',
          time: '09:03',
          detail: '没有可用的研究结果',
          receipts: []
        }
      ]
    }
  })

  render(
    <MemoryRouter initialEntries={['/operator']}>
      <DailyWork ctx={{ rest } as unknown as PluginContext} />
    </MemoryRouter>
  )
  await screen.findByText('部分完成')
  expect(screen.getByText('已读取 53 条')).toBeTruthy()
  expect(screen.getByText('已跳过')).toBeTruthy()
  expect(screen.getAllByRole('article').map(el => el.querySelector('h3')?.textContent)).toEqual([
    '挑选写作选题',
    '接收互动通知'
  ])
  expect(screen.queryByText(/需要你处理/)).toBeNull()

  for (const raw of screen.getAllByText(/Error invoking/)) {
    expect(raw.closest('details')?.open).toBe(false)
  }

  fireEvent.click(screen.getByRole('button', { name: '重新接收知乎通知' }))
  await screen.findByText(/知乎通知已重新接收/)
  fireEvent.click(screen.getByRole('button', { name: '工作日历' }))
  await screen.findByText('部分完成')
  expect(screen.queryByRole('button', { name: '重新接收知乎通知' })).toBeNull()
  expect(screen.getByText('今日发稿')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '只看异常' }))
  expect(screen.queryByText('今日发稿')).toBeNull()
  expect(screen.queryByText('已跳过')).toBeNull()
  expect(screen.getByText('部分完成')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '2026-12-31' }))
  expect(screen.getByText('明日发稿')).toBeTruthy()
  expect(screen.queryByRole('button', { name: '只看异常' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '回到今天' }))
  expect(screen.getByText('已跳过')).toBeTruthy()
  expect(rest.mock.calls.filter(([, opts]) => opts)).toEqual([
    ['/messages/sync-notifications', expect.objectContaining({ body: { platform: 'zhihu' }, method: 'POST' })]
  ])
})

it.each(['week', 'history'])('旧链接 %s 打开同一个工作日历，能看排期、异常和全部主题', async view => {
  const rest = start('/operator?view=' + view)
  const nav = screen.getByRole('navigation', { name: '工作计划分类' })
  expect(Array.from(nav.querySelectorAll('button'), b => b.textContent)).toEqual(['今日日程', '工作日历', '每日计划'])
  expect(screen.getByRole('button', { name: '工作日历' }).getAttribute('aria-pressed')).toBe('true')
  await screen.findByRole('button', { name: '只看异常' })
  fireEvent.click(screen.getByRole('button', { name: '2026-12-29' }))
  expect(screen.queryByText('08:00 – 18:00')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '2026-12-31' }))
  expect(screen.getByText('08:00 – 18:00')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '全部主题记录' }))
  await screen.findByText('本业务的全部主题')
  expect(screen.getByLabelText('当前页').textContent).toContain('business_id=shop&topic_id=cafe')
  expect(rest.mock.calls.filter(([, options]) => options)).toEqual([])
})
