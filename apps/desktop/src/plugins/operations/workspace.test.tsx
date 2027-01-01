import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { useEffect, useState } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { $loginActivity } from './login-activity'
import { OverviewPage } from './overview'
import { catalog as planCatalog } from './plan-fixtures'
import { ExecutionPlanLink, WorkspaceManagement } from './workspace-management'
import { WorkspaceNavigationGuard } from './workspace-navigation-guard'
import { WorkspacePage } from './workspace-page'
import { WorkspacePicker } from './workspace-picker'
import { $workspaceDirty, $workspaces, chooseScope, ownerKey, scopedContext, scopeKey } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')
  const { useStore } = await import('@nanostores/react')

  return { ...sdk, host: { navigate: vi.fn(), connections:vi.fn(async()=>[]), profileRoutes:vi.fn(async()=>[{connectionId:'local',profile:'test',targetProfile:'test',mode:'local'}]), newChat:vi.fn(), state: { requestOwner: atom({ connectionId: 'local', profile: 'test' }) } }, useValue: useStore }
})
const owner = { connectionId: 'local', profile: 'test' }
const requestOwner = host.state.requestOwner as WritableAtom<typeof owner>
const first = { business_id: 'a', topic_id: 'one' }, second = { business_id: 'b', topic_id: 'two' }

const catalog = {
  businesses: [{ id: 'a', name: '甲业务', category: '', archived: 0, paused: 0, account: 'aa' }, { id: 'b', name: '乙业务', category: '', archived: 0, paused: 0, account: 'bb' }],
  topics: [{ id: 'one', business_id: 'a', name: '同名主题', archived: 0 }, { id: 'two', business_id: 'b', name: '同名主题', archived: 0 }],
  accounts: [{ id: 'aa', identity: '', conflict: '', held: 0 }, { id: 'bb', identity: '', conflict: '', held: 0 }]
}

afterEach(() => { cleanup(); $workspaces.set({}); $workspaceDirty.set({}); requestOwner.set(owner); vi.clearAllMocks() })

function Probe({ ctx }: { ctx: PluginContext }) {
  const [label, setLabel] = useState('加载中')
  useEffect(() => {
    let disposed = false
    void ctx.rest<{ label: string }>('/state').then(value => { if (!disposed) { setLabel(value.label) } })

    return () => { disposed = true }
  }, [ctx])

  return <p>{label}</p>
}

it('binds each request to immutable Profile, business and topic ownership', async () => {
  const rest = vi.fn(async () => ({}))
  const ctx = { rest } as unknown as PluginContext
  const a = scopedContext(ctx, owner, first), b = scopedContext(ctx, owner, second)
  await a.rest('/sources?cursor=2')
  await b.rest('/sources?cursor=2')
  expect(rest.mock.calls).toEqual([
    ['/sources?cursor=2&business_id=a&topic_id=one', { owner }],
    ['/sources?cursor=2&business_id=b&topic_id=two', { owner }]
  ])
})

it('discards a late page response after switching and resolves an explicitly scoped link', async () => {
  let resolveOld!: (value: { label: string }) => void

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path.startsWith('/state') && path.includes('topic_id=one')) { return new Promise(resolve => { resolveOld = resolve }) }

    if (path.startsWith('/state')) { return { label: '乙主题资料' } }

    return {}
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter><WorkspacePage ctx={ctx}>{scoped => <Probe ctx={scoped} />}</WorkspacePage></MemoryRouter>)
  await waitFor(() => expect(resolveOld).toBeTypeOf('function'))
  act(() => chooseScope(owner, second))
  expect(await screen.findByText('乙主题资料')).toBeTruthy()
  await act(async () => resolveOld({ label: '甲主题旧响应' }))
  expect(screen.queryByText('甲主题旧响应')).toBeNull()
  expect(rest.mock.calls.some(([path]) => path === '/policy?business_id=b&topic_id=two')).toBe(true)
})

it('requires discarding unsaved configuration before changing business', async () => {
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : {})
  const ctx = { rest } as unknown as PluginContext
  render(<><WorkspacePicker ctx={ctx} /><WorkspaceNavigationGuard /></>)
  const picker = await screen.findByRole('button', { name: /当前业务与主题，甲业务/ })
  act(() => $workspaceDirty.set({ [ownerKey(owner)]: scopeKey(owner, first) }))
  fireEvent.keyDown(picker, { key: 'ArrowDown' })
  fireEvent.click(await screen.findByRole('menuitem', { name: '乙业务 / 同名主题' }))
  expect($workspaces.get()[ownerKey(host.state.requestOwner.get())].selected).toEqual(first)
  fireEvent.click(screen.getByRole('button', { name: '放弃修改并切换' }))
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(second)
})

it('opens the directory from the scope picker without changing the current topic', async () => {
  const ctx = { rest: vi.fn(async () => catalog) } as unknown as PluginContext
  render(<WorkspacePicker ctx={ctx} />)
  fireEvent.keyDown(await screen.findByRole('button', { name: /当前业务与主题，甲业务/ }), { key: 'ArrowDown' })
  fireEvent.click(await screen.findByRole('menuitem', { name: '管理业务与主题' }))
  expect(host.navigate).toHaveBeenCalledWith('/operations/workspaces')
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
})

it('only shows confirmed login warnings for the selected business', async () => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}

    if (path.startsWith('/platforms?')) {return { platforms: [{ name: '小红书',
      state: path.includes('business_id=a') ? 'logged_out' : 'unchecked' }] }}

    return {}
  })

  render(<WorkspacePicker ctx={{ rest } as unknown as PluginContext} />)
  await waitFor(() => expect($loginActivity.get().attention).toBe('小红书：需要登录'))
  fireEvent.keyDown(screen.getByRole('button', { name: /当前业务与主题，甲业务/ }), { key: 'ArrowDown' })
  fireEvent.click(await screen.findByRole('menuitem', { name: '乙业务 / 同名主题' }))
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.startsWith('/platforms?business_id=b&topic_id=two'))).toBe(true))
  expect($loginActivity.get().attention).toBeFalsy()
})

it('lets a reset workspace recover from a stale record URL without loading old data', async () => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') { return catalog }

    if (path.startsWith('/policy?business_id=deleted')) { throw new Error('业务或主题不存在') }

    if (path.startsWith('/state')) { return { label: '新的空白业务' } }

    return {}
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter initialEntries={['/?business_id=deleted&topic_id=deleted']}><WorkspacePage ctx={ctx}>{scoped => <Probe ctx={scoped} />}</WorkspacePage></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: '返回当前业务' }))
  expect(await screen.findByText('新的空白业务')).toBeTruthy()
  expect(rest.mock.calls.filter(([path]) => path.startsWith('/state')).every(([path]) => path.includes('business_id=a&topic_id=one'))).toBe(true)
})

it('drops the previous Profile URL scope when switching Profiles', async () => {
  const rest = vi.fn(async (path: string, options?: { owner?: { profile?: string } }) => {
    if (path === '/workspaces') { return catalog }

    if (path.startsWith('/state')) { return { label: `${options?.owner?.profile}:${path}` } }

    return {}
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter initialEntries={['/?business_id=b&topic_id=two']}><WorkspacePage ctx={ctx}>{scoped => <Probe ctx={scoped} />}</WorkspacePage></MemoryRouter>)
  await screen.findByText('test:/state?business_id=b&topic_id=two')
  act(() => requestOwner.set({ connectionId: 'local', profile: 'second' }))
  await screen.findByText('second:/state?business_id=a&topic_id=one')
  expect(rest.mock.calls.some(([path, options]) => path === '/policy?business_id=b&topic_id=two' && options?.owner?.profile === 'second')).toBe(false)
})

it('browses another business without selecting it and confirms before creating a copy', async () => {
  const rest = vi.fn(async (path: string, options?: { method?: string }) => {
    if (path === '/workspaces/summary') {return { items: [] }}

    if (options?.method === 'POST') {return { business_id: 'b', topic_id: 'new' }}

    return catalog
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter><WorkspaceManagement ctx={ctx} /><WorkspaceNavigationGuard /></MemoryRouter>)
  const group = within((await screen.findByRole('heading', { name: '乙业务' })).closest('details')!)
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
  fireEvent.click(group.getByText('主题管理'))
  fireEvent.click(group.getByRole('button', { name: '复制配置为新主题' }))
  fireEvent.change(group.getByLabelText('复制配置为新主题名称'), { target: { value: '新方向' } })
  act(() => $workspaceDirty.set({ [ownerKey(owner)]: scopeKey(owner, first) }))
  fireEvent.click(screen.getByRole('button', { name: '确认复制配置为新主题' }))
  fireEvent.click(screen.getByRole('button', { name: '继续编辑' }))
  expect(rest.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(0)
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
  fireEvent.click(screen.getByRole('button', { name: '确认复制配置为新主题' }))
  fireEvent.click(screen.getByRole('button', { name: '放弃修改并切换' }))
  await waitFor(() => expect(host.navigate).toHaveBeenCalledWith('/operations/workspaces?view=plan&business_id=b&topic_id=new'))
  expect(rest).toHaveBeenCalledWith('/workspaces', { owner, method: 'POST', body: { action: 'create', name: '新方向', business_id: 'b', copy_topic: 'two' } })
})

it('lists archived businesses and topics alongside active ones with read-only access', async () => {
  const data = {
    ...catalog,
    businesses: catalog.businesses.map(b => ({ ...b, archived: Number(b.id === 'b') })),
    topics: [...catalog.topics, { id: 'old', business_id: 'a', name: '旧主题', archived: 1 }]
  }

  const ctx = { rest: async (path: string) => path === '/workspaces' ? data : { items: [] } } as unknown as PluginContext
  render(<MemoryRouter><WorkspaceManagement ctx={ctx} /></MemoryRouter>)
  const archivedBusiness = within((await screen.findByRole('heading', { name: '乙业务（已归档）' })).closest('details')!)
  expect(archivedBusiness.getByRole('button', { name: '查看只读详情' })).toBeTruthy()
  const activeBusiness = within(screen.getByRole('heading', { name: '甲业务' }).closest('details')!)
  expect(activeBusiness.getByText('旧主题')).toBeTruthy()
  expect(activeBusiness.getByRole('button', { name: /打开运营计划/ })).toBeTruthy()
  fireEvent.click(activeBusiness.getByRole('button', { name: '查看只读详情' }))
  expect(host.navigate).toHaveBeenCalledWith('/operations/workspaces?view=plan&business_id=a&topic_id=old')
  expect(screen.queryByRole('checkbox', { name: '查看已归档' })).toBeNull()
})

it('pauses only the chosen business from the directory', async () => {
  const rest = vi.fn(async (path: string) => path === '/workspaces' ? catalog : { items: [] })
  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter><WorkspaceManagement ctx={ctx} /></MemoryRouter>)
  await screen.findByText('管理「乙业务」')
  expect(screen.queryByRole('button', { name: '暂停全部运营' })).toBeNull()
  fireEvent.click(screen.getByText('管理「乙业务」'))
  const group = within(screen.getByRole('heading', { name: '乙业务' }).closest('details')!)
  fireEvent.click(group.getByRole('button', { name: '暂停业务' }))
  fireEvent.click(group.getByRole('button', { name: '确认暂停业务' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/workspaces', {
    owner, method: 'POST', body: { action: 'pause', kind: 'businesses', id: 'b' }
  }))
})

it('opens archived topics as read-only and links their history with explicit ownership', async () => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return { ...catalog, businesses: catalog.businesses.map(b => ({ ...b, archived: Number(b.id === 'b') })) }}

    if (path.startsWith('/blueprints?')) {return { templates: [], policy: { goal: '归档前的目标', modules: {}, times: {} } }}

    return {}
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter initialEntries={['/operations/workspaces?view=plan&business_id=b&topic_id=two']}>
    <WorkspaceManagement ctx={ctx} /></MemoryRouter>)
  expect(await screen.findByText('归档前的目标')).toBeTruthy()
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(second)
  expect(screen.queryByRole('button', { name: '保存设置' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '查看运营历史' }))
  expect(host.navigate).toHaveBeenCalledWith('/cron?tab=history&historyView=operations.ledger&business_id=b&topic_id=two')
})

it.each(['business_id=a', 'business_id=&topic_id=', 'business_id=a&topic_id=two'])('rejects invalid plan ownership %s before loading an editor', async query => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}
    throw new Error('归属不匹配')
  })

  render(<MemoryRouter initialEntries={['/operations/workspaces?view=plan&' + query]}>
    <WorkspaceManagement ctx={{ rest } as unknown as PluginContext} /></MemoryRouter>)
  expect(await screen.findByRole('alert')).toBeTruthy()
  expect(rest.mock.calls.some(([path]) => path.startsWith('/blueprints'))).toBe(false)
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
})

it('uses the ownership saved with a historical execution even when a different topic is selected', () => {
  $workspaces.set({ [ownerKey(owner)]: { selected: first, catalog } })
  const view = render(<ExecutionPlanLink context={{ ...second, topic: '历史主题' }} owner={owner} />)
  fireEvent.click(screen.getByRole('button', { name: /历史主题/ }))
  expect(host.navigate).toHaveBeenCalledWith('/operations/workspaces?view=plan&business_id=b&topic_id=two')
  view.rerender(<ExecutionPlanLink context={{ topic: '只有名称' }} owner={owner} />)
  expect(screen.queryByRole('button')).toBeNull()
  view.rerender(<ExecutionPlanLink context={second} owner={{ ...owner, profile: 'other' }} />)
  expect(screen.queryByRole('button')).toBeNull()
})

it('controls the summary card’s topic without switching the selected workspace', async () => {
  let version = 3
  let paused = false

  const rest = vi.fn(async (path: string, options?: { body?: { action: string } }) => {
    if (path === '/workspaces') {return catalog}

    if (path === '/workspaces/summary') {return { items: [
      { ...catalog.topics[1], version, paused, enabled: true, counts: {}, running: [] }
    ] }}

    if (path === '/plan/control?business_id=b&topic_id=two') {
      if (options?.body?.action === 'run') {return { detail: '当天未完成的步骤已安排' }}
      paused = options?.body?.action === 'pause'

      return { version: ++version }
    }

    throw new Error('离线')
  })

  render(<MemoryRouter><OverviewPage ctx={{ rest } as unknown as PluginContext} /></MemoryRouter>)
  await screen.findByRole('region',{name:'业务运行汇总'})
  fireEvent.click(screen.getByRole('button', { name: '全部业务' }))
  fireEvent.click(await screen.findByRole('button', { name: '暂停' }))
  expect(rest).toHaveBeenCalledWith('/plan/control?business_id=b&topic_id=two', {
    owner, method: 'POST', body: { action: 'pause', version: 3 }
  })
  const resume = await screen.findByRole('button', { name: '恢复' })
  expect((screen.getByRole('button', { name: '继续任务' }) as HTMLButtonElement).disabled).toBe(true)
  await waitFor(() => expect((resume as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(resume)
  const run = screen.getByRole('button', { name: '继续任务' }) as HTMLButtonElement
  await waitFor(() => expect(run.disabled).toBe(false))
  fireEvent.click(run)
  await screen.findByText('当天未完成的步骤已安排')
  expect(rest).toHaveBeenCalledWith('/plan/control?business_id=b&topic_id=two', {
    owner, method: 'POST', body: { action: 'run', version: 5, request_id: expect.any(String) }
  })
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
  expect(host.navigate).not.toHaveBeenCalled()
})

it('queues a confirmed rerun for the clicked card and keeps its receipt when a stage fails', async () => {
  const report = { id: 'batch', day: '2026-12-09', state: 'failed', detail: '资料整理超时',
    steps: [{ stage: 'organize', title: '资料整理', state: 'failed', detail: '模型超时' }] }

  let submitted = false

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}

    if (path === '/workspaces/summary') {return { items: [
      { ...catalog.topics[1], version: 3, enabled: true, running: [], counts: {}, rerun: submitted ? report : null }
    ] }}

    if (path === '/plan/rerun?business_id=b&topic_id=two') {
      submitted = true

      return { ...report, state: 'pending', detail: '已加入重跑队列' }
    }

    throw new Error('离线')
  })

  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)

  try {
    render(<MemoryRouter><OverviewPage ctx={{ rest } as unknown as PluginContext} /></MemoryRouter>)
    await screen.findByRole('region',{name:'业务运行汇总'})
    fireEvent.click(screen.getByRole('button', { name: '全部业务' }))
    const button = await screen.findByRole('button', { name: '重新执行本计划' })
    fireEvent.click(button)
    expect(submitted).toBe(false)
    fireEvent.click(button)
    await screen.findByText(/重新执行.*执行失败/)
    expect(rest).toHaveBeenCalledWith('/plan/rerun?business_id=b&topic_id=two', {
      owner, method: 'POST', body: { version: 3, request_id: expect.any(String) }
    })
    expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
  } finally {
    confirm.mockRestore()
  }
})

it.each(['业务与主题', '业务运行汇总'])('edits the clicked topic in place from %s', async entry => {
  let name = '乙计划'

  const rest = vi.fn(async (path: string, options?: { body?: { policy?: { topic: string } } }) => {
    if (path === '/workspaces') {return catalog}

    if (path.startsWith('/workspaces/summary')) {return { items: [
      { id: 'two', business_id: 'b', name: '同名主题', counts: {}, running: [] }
    ] }}

    if (path.startsWith('/overview')) {throw new Error('离线')}

    if (path.startsWith('/blueprints/preview?')) {return { changes: [], blocking: [] }}

    if (path === '/blueprints?business_id=b&topic_id=two') {return planCatalog(name)}

    if (path === '/quick-start?business_id=b&topic_id=two') {name = options!.body!.policy!.topic}

    return {}
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter>
    {entry === '业务与主题' ? <WorkspaceManagement ctx={ctx} /> : <OverviewPage ctx={ctx} />}
    <WorkspaceNavigationGuard />
  </MemoryRouter>)

  if (entry === '业务运行汇总') {
    await screen.findByRole('region',{name:entry})
    fireEvent.click(screen.getByRole('button', { name: '全部业务' }))
  }

  const container = entry === '业务与主题'
    ? (await screen.findByRole('heading', { name: '乙业务' })).closest('details')!
    : (await screen.findByText('乙业务 / 同名主题')).closest('article')!

  const trigger = within(container).getByRole('button', { name: entry==='业务运行汇总'?'编辑计划':'打开运营计划' })
  fireEvent.click(trigger)
  const dialog = within(await screen.findByRole('dialog', { name: /运营计划/ }))
  const input = await dialog.findByDisplayValue('乙计划')
  expect(dialog.queryByRole('button', { name: '继续任务' })).toBeNull()
  fireEvent.change(input, { target: { value: '修改后的计划' } })
  fireEvent.click(dialog.getByRole('button', { name: '关闭' }))
  fireEvent.click(await screen.findByRole('button', { name: '继续编辑' }))
  expect(dialog.getByDisplayValue('修改后的计划')).toBe(input)
  const save = dialog.getByRole('button', { name: '保存设置' })
  await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
  fireEvent.click(save)
  await dialog.findByText('已保存，可继续补充详细设置。')
  fireEvent.click(dialog.getByRole('button', { name: '关闭' }))
  await waitFor(() => expect(trigger.ownerDocument.activeElement).toBe(trigger))
  expect(host.navigate).not.toHaveBeenCalled()
  fireEvent.click(trigger)
  const saved = await screen.findByDisplayValue('修改后的计划')
  fireEvent.change(saved, { target: { value: '放弃的修改' } })
  fireEvent.keyDown(saved, { key: 'Escape' })
  fireEvent.click(await screen.findByRole('button', { name: /放弃修改并/ }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(name).toBe('修改后的计划')
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
})

it('reads a scoped daily snapshot without loading the overview and switches to a debug version', async () => {
  const versions = ['daily', 'debug'].map(kind => ({ kind, id: kind, created: '2026-11-30T08:00:00Z' }))

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}

    if (path.startsWith('/policy?')) {return {}}

    if (path.startsWith('/reports/reader?')) {
      const params = new URL(path, 'http://test').searchParams
      expect(params.get('topic_id')).toBe('two')
      const id = params.get('record')

      return { days: ['2026-11-30'], versions, report: { id, day: '2026-11-30', markdown: id === 'debug' ? '## 调试结果' : '## 今日成果',
        close_receipt: id === 'daily' ? {mode: 'automatic', attempts: 2} : undefined } }
    }

    throw new Error('总览不可用')
  })

  render(<MemoryRouter initialEntries={['/overview?tab=reports&record=daily&business_id=b&topic_id=two']}>
    <OverviewPage ctx={{ rest } as unknown as PluginContext} />
  </MemoryRouter>)
  expect(await screen.findByRole('heading', { name: '今日成果' })).toBeTruthy()
  expect(screen.getByText(/自动补生成成功.*2 次/)).toBeTruthy()
  expect(screen.queryByText('业务运行汇总')).toBeNull()
  fireEvent.change(screen.getByLabelText('当日版本'), { target: { value: 'debug' } })
  expect(await screen.findByRole('heading', { name: '调试结果' })).toBeTruthy()
  expect(screen.queryByText(/自动补生成成功/)).toBeNull()
  expect(rest.mock.calls.some(([path]) => path.startsWith('/overview'))).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: '返回首页' }))
  expect(host.navigate).toHaveBeenCalledWith('/overview?business_id=b&topic_id=two')
})

it('queues only the selected missing report even with no previous snapshots', async () => {
  const pending = { day: '2026-11-28', state: 'review', attempts: 2, last: 'failed', ticket: 'original' }
  const requests: unknown[] = []

  const rest = vi.fn(async (path: string, options?: {method?: string; body?: unknown}) => {
    if (path === '/workspaces') {return catalog}

    if (path.startsWith('/policy?')) {return {}}

    if (path.startsWith('/reports/reader?')) {
      return { days: [], versions: [], report: null, recovery: [
        requests.length ? { day: pending.day, state: 'requested' } : pending,
        {day: '2026-11-29', state: 'dependency'}, {day: '2026-11-30', state: 'automatic', last: 'interrupted'}
      ] }
    }

    if (path.startsWith('/reports/retry?')) {
      requests.push([path, options?.method, options?.body])

      return { day: pending.day, state: 'requested' }
    }

    throw new Error('意外请求')
  })

  render(<MemoryRouter initialEntries={['/overview?tab=reports&business_id=b&topic_id=two']}>
    <OverviewPage ctx={{ rest } as unknown as PluginContext} />
  </MemoryRouter>)
  const card = within(await screen.findByRole('region', { name: '待生成的日报' }))
  expect(card.getByText(/前置步骤/)).toBeTruthy()
  expect(card.getByText(/自动补生成一次/)).toBeTruthy()
  expect(card.getAllByRole('button', {name:/补生成/})).toHaveLength(1)
  fireEvent.click(card.getByRole('button', { name: '核对执行记录' }))
  expect(host.navigate).toHaveBeenCalledWith('/cron?tab=history&historyView=operations.ledger&business_id=b&topic_id=two')
  expect(requests).toEqual([])
  fireEvent.click(card.getByRole('button', {name:'补生成 2026-11-28 的日报'}))
  await screen.findByText(/已申请补生成/)
  expect(requests).toEqual([['/reports/retry?business_id=b&topic_id=two','POST',{day:pending.day,ticket:'original'}]])
  expect(screen.queryByRole('button', {name:/补生成 2026-11-28/})).toBeNull()
})

it.each(['storage', 'busy'])('keeps a %s incident visible while its topic cannot open and refreshes without rerunning it', async reason => {
  let repaired = false
  const occupied = reason === 'busy'

  const issue = { state: 'blocked', failures: 2, reason, detail: occupied ? '主题数据库正忙，请等待下次调度。' : '请检查磁盘空间。',
    since: '2026-12-15T11:00:00Z', last_at: '2026-12-16T12:30:00Z' }

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}

    if (path === '/workspaces/summary') {
      return {items: catalog.topics.map(t => ({
        ...t, version: 2, enabled: true, paused: false, counts: {}, running: [],
        unavailable: !repaired && t.id === 'two',
        busy: occupied && !repaired && t.id === 'two',
        dispatch: t.id === 'one' ? undefined : repaired
          ? {...issue, state: 'recovered', recovered_at: '2026-12-16T13:04:00Z'} : issue
      }))}
    }

    throw new Error('意外请求')
  })

  render(<MemoryRouter initialEntries={['/overview?section=workspace-summary']}>
    <OverviewPage ctx={{rest} as unknown as PluginContext} />
  </MemoryRouter>)
  const summary = within(await screen.findByRole('region',{name:'业务运行汇总'}))
  const broken = within((await summary.findByText('乙业务 / 同名主题')).closest('article')!)
  const healthy = within(summary.getByText('甲业务 / 同名主题').closest('article')!)
  expect(broken.getByText(occupied ? /调度等待.*2 次/ : /调度受阻.*2 次/)).toBeTruthy()
  expect(broken.getByText(issue.detail)).toBeTruthy()

  if (occupied) {
    expect(broken.getByText(/数据库正忙/)).toBeTruthy()
    expect(broken.queryByText(/失败/)).toBeNull()
  }

  expect(broken.queryByText('继续任务')).toBeNull()
  expect(healthy.queryByText(/调度受阻/)).toBeNull()
  repaired = true
  fireEvent.click(broken.getByRole('button', { name: '刷新状态' }))
  await screen.findByText(/调度检查已恢复/)
  expect(screen.queryByText(/^调度受阻 ·|调度等待/)).toBeNull()
  expect(screen.getByText(/此前调度受阻 2 次，原任务结果仍需核对/)).toBeTruthy()
  expect(rest.mock.calls.some(([path]) => path.includes('/control'))).toBe(false)
})

it('opens the overview system-schedule link with the summary expanded across businesses', async () => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {return catalog}

    if (path === '/workspaces/summary') {return { items: catalog.topics.map(t => ({
      ...t, version: 2, enabled: true, paused: false, counts: {source: 9}, running: [], unverified: {count:2,oldest_day:'2026-11-07'},
      carryover: t.id === 'one'
        ? {day:'2026-11-09',count:0,publications:0,interactions:0,oldest_day:null,
           inbox:{total:2,manual:1,approved:1,oldest_day:'2026-11-02'}}
        : {day:'2026-11-10',count:4,publications:1,interactions:3,oldest_day:'2026-11-06'},
      report_gaps:{count:3,oldest_day:'2026-11-04'},
      blocker:{kind:'providers',stage:'topics',detail:'模型凭据不可用',at:null}
    })) }}

    throw new Error('总览离线')
  })

  render(<MemoryRouter initialEntries={['/overview?section=workspace-summary']}><OverviewPage ctx={{ rest } as unknown as PluginContext} /></MemoryRouter>)
  const summary = await screen.findByRole('region',{name:'业务运行汇总'})
  expect(within(summary).getByRole('button',{name:'全部业务'}).getAttribute('aria-pressed')).toBe('true')
  expect(await within(summary).findByText('甲业务 / 同名主题')).toBeTruthy()
  expect(within(summary).getByText('乙业务 / 同名主题')).toBeTruthy()
  fireEvent.click(within(summary).getByRole('button',{name:/跨日待核对 2 条.*通知 2.*2026-11-02/}))
  expect(host.navigate).toHaveBeenLastCalledWith('/cron?tab=history&historyView=operations.unverified&carryover=2026-11-09&business_id=a&topic_id=one')
  const card = within(within(summary).getByText('乙业务 / 同名主题').closest('article')!)
  fireEvent.click(card.getByRole('button', { name: /9 条采集来源/ }))
  expect(host.navigate).toHaveBeenLastCalledWith('/materials?tab=sources&business_id=b&topic_id=two')
  fireEvent.click(card.getByRole('button', { name: /待核验发布 2 条/ }))
  expect(host.navigate).toHaveBeenLastCalledWith('/content?tab=published&status=unverified&business_id=b&topic_id=two')
  fireEvent.click(card.getByRole('button', { name: /跨日待核对 4 条.*发布 1.*互动 3.*2026-11-06/ }))
  expect(host.navigate).toHaveBeenLastCalledWith('/cron?tab=history&historyView=operations.unverified&carryover=2026-11-10&business_id=b&topic_id=two')
  fireEvent.click(card.getByRole('button', { name: /待生成日报 3 份/ }))
  expect(host.navigate).toHaveBeenLastCalledWith('/overview?tab=reports&business_id=b&topic_id=two')
  fireEvent.click(card.getByRole('button', { name: '检查模型配置' }))
  expect(host.navigate).toHaveBeenLastCalledWith('/settings?tab=providers&business_id=b&topic_id=two')
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(first)
})

it('opens the primary business conversation after an explicit new business save, without enabling a plan', async () => {
  let created = false
  const next = { business_id: 'c', topic_id: 'three' }

  const rest = vi.fn(async (path: string, options?: { method?: string }) => {
    if (path === '/workspaces' && options?.method === 'POST') {
      created = true

      return next
    }

    if (path === '/workspaces') {return created ? {
      ...catalog, current_business_id: 'c', run_epoch: 8,
      businesses: [...catalog.businesses, { id: 'c', name: '新咖啡店', category: '', account: 'aa', archived: 0, paused: 0, folder: '/coffee' }],
      topics: [...catalog.topics, { id: 'three', name: '咖啡', business_id: 'c', archived: 0 }]
    } : { ...catalog, current_business_id: 'a', run_epoch: 7 }}

    if (path === '/workspaces/summary') {return { items: [] }}

    if (path.startsWith('/workspaces/folder-choice?')) {return { path: '/coffee' }}

    if (path.startsWith('/business-folder?')) {return { folder: '/coffee' }}

    if (path.startsWith('/assistant/business-chat?')) {return { name: '新咖啡店', business: 'c', epoch: 8, read_only: false, assistant: {}, session_id: null }}

    return {}
  })

  const ctx = { rest } as unknown as PluginContext
  render(<MemoryRouter initialEntries={['/operations/workspaces?view=new']}><WorkspaceManagement ctx={ctx}/></MemoryRouter>)
  const intro = await screen.findByLabelText('你想让我帮你运营什么？')
  fireEvent.change(intro, {target:{value:'我开了一家新咖啡店'}})
  await waitFor(() => expect((screen.getByText('确认新建业务') as HTMLButtonElement).disabled).toBe(false))
  fireEvent.change(intro, {target:{value:'我开了一家新咖啡店，希望吸引附近的上班族'}})
  await waitFor(() => expect((screen.getByText('确认新建业务') as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(screen.getByText('确认新建业务'))
  await waitFor(() => expect(host.newChat).toHaveBeenCalledOnce())
  expect(host.newChat).toHaveBeenCalledWith(expect.objectContaining(owner),expect.objectContaining({
    firstMessage:expect.objectContaining({cwd:'/coffee',origin:expect.objectContaining({preparePath:'/assistant/prepare?kind=business&business=c'})})
  }))
  expect($workspaces.get()[ownerKey(owner)].selected).toEqual(next)
  expect(rest.mock.calls.some(([path])=>path.startsWith('/quick-start'))).toBe(false)
  expect(rest).toHaveBeenCalledWith('/workspaces',expect.objectContaining({body:expect.objectContaining({name:'新咖啡店',request_id:expect.stringMatching(/^[a-f0-9-]{36}$/),audience:'附近的上班族'})}))
})
