import type * as PluginSdk from '@hermes/plugin-sdk'
import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AssistantHome } from './assistant-home'
import { PlanCard, type PlanTask } from './operator-tasks'
import { applyMode, initialPlan } from './plan-config'
import { PlanEditor } from './plan-editor'
import { catalog } from './plan-fixtures'
import { SimplePlan } from './simple-plan'
import { simpleProblem } from './simple-problem'
import { modeFor, suggestBusiness } from './simple-start'
import { works } from './work-gallery'
import { $workspaces, ownerKey } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async original => {
  const sdk = await original<typeof PluginSdk>()
  const { atom } = await import('nanostores')

  return {
    ...sdk,
    host: {
      navigate: vi.fn(),
      openSession: vi.fn(),
      newChat: vi.fn(),
      profileRoutes: vi.fn(async () => [
        { connectionId: 'local', profile: 'one', mode: 'local', targetProfile: 'one' }
      ]),
      state: { requestOwner: atom({ connectionId: 'local', profile: 'one' }) }
    }
  }
})
afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.clearAllMocks()
})
const owner = { connectionId: 'local', profile: 'one' }
const business = { id: 'shop', name: '咖啡店', folder: '/coffee', paused: 0, archived: 0, account: 'a', category: '' }
const scope = { business_id: 'shop', topic_id: 'topic' }

const state = {
  current_business_id: 'shop',
  run_epoch: 3,
  businesses: [business],
  topics: [{ id: 'topic', business_id: 'shop', name: '咖啡', archived: 0 }],
  accounts: []
}

const primary = {
  business: 'shop',
  read_only: false,
  epoch: 3,
  session_id: 'existing',
  name: '咖啡店',
  assistant: { revision: 0 }
}

const context = (rest: PluginContext['rest'] | ReturnType<typeof vi.fn>) => ({ rest }) as unknown as PluginContext

it('opens the active business session from the assistant with no write or generation', async () => {
  const rest = vi.fn(async (path: string) => (path === '/workspaces' ? state : primary))
  render(<AssistantHome chat ctx={context(rest)} />)
  await waitFor(() =>
    expect(host.openSession).toHaveBeenCalledWith('existing', expect.objectContaining({ profile: 'one' }))
  )
  expect(host.newChat).not.toHaveBeenCalled()
  expect(rest.mock.calls.map(([path]) => path)).toEqual(['/workspaces', '/assistant/business-chat?business=shop'])
})

it('does not reopen or resume a stopped business', async () => {
  const rest = vi.fn().mockResolvedValue({ ...state, current_business_id: null })
  render(<AssistantHome ctx={context(rest)} />)
  await screen.findByText('当前没有运行中的业务')
  expect(host.newChat).not.toHaveBeenCalled()
  expect(host.openSession).not.toHaveBeenCalled()
  expect(rest).toHaveBeenCalledOnce()
})

it('keeps intro and demo free of platform calls', async () => {
  const rest = vi.fn(async (path: string) =>
    path === '/workspaces'
      ? {
          ...state,
          businesses: [{ ...business, folder: null, name: '我的业务' }],
          topics: [{ ...state.topics[0], name: '未设置主题' }]
        }
      : { ...primary, session_id: null }
  )

  render(<AssistantHome ctx={context(rest)} />)
  fireEvent.click(await screen.findByText('体验咖啡店演示'))
  fireEvent.click(screen.getByText('模拟审核通过'))
  expect(rest).toHaveBeenCalledTimes(2)
  expect(host.openSession).not.toHaveBeenCalled()
  expect(host.newChat).not.toHaveBeenCalled()
})

it('drops a response arriving after a change of business', async () => {
  let finish!: (v: unknown) => void

  const rest = vi.fn((path: string) =>
    path === '/workspaces'
      ? Promise.resolve(state)
      : new Promise(resolve => {
          finish = resolve
        })
  )

  render(<AssistantHome ctx={context(rest)} />)
  await waitFor(() => expect(rest).toHaveBeenCalledTimes(2))
  await act(async () => {
    $workspaces.set({ [ownerKey(owner)]: { catalog: { ...state, run_epoch: 4 }, selected: scope } })
    finish(primary)
  })
  expect(host.openSession).not.toHaveBeenCalled()
})

it('uses simple setup by default and requires a decision before enabling external actions', async () => {
  const start = catalog('选豆')
  start.version = 0
  start.policy.allowed = { publish: true, reply: true, dm: true, comment: true, follow: false }
  expect(initialPlan(start)).toMatchObject({
    image_mode: 'basic',
    allowed: { publish: false, dm: false, comment: false, reply: false }
  })
  const rest = vi.fn(async (path: string) => (path === '/blueprints' ? start : { changes: [], blocking: [] }))
  render(<PlanEditor ctx={context(rest)} owner={owner} />)
  expect(await screen.findByText('更多设置')).toBeTruthy()
  expect(screen.queryByRole('tab', { name: '日常操作' })).toBeNull()
  expect(screen.getByRole('button', { name: '内容助手' }).getAttribute('aria-pressed')).toBe('true')
  fireEvent.click(screen.getByRole('button', { name: '半自动运营' }))
  expect(screen.getByText('确认选择，待保存')).toBeTruthy()
  expect((screen.getByText('开始运营') as HTMLButtonElement).disabled).toBe(true)
  expect(rest.mock.calls.some(([p]) => p === '/quick-start')).toBe(false)
})

it('does not mutate a saved policy when comparing work modes', () => {
  const original = catalog('选豆').policy
  const copy = structuredClone(original)
  const change = vi.fn()
  render(<SimplePlan busy={false} change={change} policy={original} />)
  fireEvent.click(screen.getByText('自主运营'))
  fireEvent.click(screen.getByText('取消选择'))
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('半自动运营'))
  fireEvent.click(screen.getByText('确认选择，待保存'))
  const assisted = change.mock.calls[0][0]
  expect(modeFor(assisted)).toBe('assisted')
  expect(modeFor({ ...assisted, allowed: { ...assisted.allowed, publish: false } })).toBe('custom')
  expect(assisted).toMatchObject({
    manual_confirmation: true,
    modules: { comments: false, dm: true, follow: false },
    allowed: { follow: false, comment: false }
  })
  const writing = applyMode(assisted, 'content')
  expect(Object.values(writing.allowed).some(Boolean)).toBe(false)
  expect(original).toEqual(copy)
  expect(initialPlan({ ...catalog('选豆'), policy: assisted })).toEqual(assisted)
})

it('keeps independent edits separate from submitted articles and opens actual publication receipts', () => {
  const common = { title: '选豆', asset_ids: [], created: '2026-12-01', id: 'post' }

  const edits = works(
    [{ ...common, cover_error: '缺少图片' }],
    [
      { id: 'continued', title: '修改', updated: '2026-12-02', article_id: 'post', cover_asset_id: 'photo' },
      { id: 'copy', title: '副本', updated: '2026-12-03' },
      { id: 'another', title: '另一份修改', updated: '2026-12-04', article_id: 'post' }
    ]
  )

  expect(edits).toHaveLength(4)
  expect(edits.find(c => c.id === 'post')).toMatchObject({ status: '待补封面' })
  expect(edits.find(c => c.id === 'writing:continued')).toMatchObject({
    asset: 'photo', status: '编辑草稿', draft: { id: 'continued' }
  })

  const cards = works(
    [{ ...common, publication_state: 'unknown', publication_action_id: 'action' }],
    [{ title: '选豆改稿', content_id: 'post', id: 'draft', updated: '2026-12-02' }]
  )

  expect(cards).toHaveLength(2)
  expect(cards.find(c => c.id === 'post')).toMatchObject({
    path: '/content?tab=published&record=action',
    status: '结果待核对'
  })
})

it('routes daily actions straight to the original topic and deduplicates linked drafts', () => {
  const task = {
    ...scope,
    status: 'completed',
    topic: '咖啡',
    label: '写作',
    manuscripts: [{ id: 'post', tab: 'drafts', title: '选豆' }]
  } as PlanTask

  const followups = [{ ...scope, topic_id: 'other', id: 'dm&1', detail: '', topic: '门店', status: 'pending' }]
  render(<PlanCard plan={{ ...scope, tasks: [task, task], reports: [], followups }} />)
  fireEvent.click(screen.getByText('看草稿（1）'))
  expect(host.navigate).toHaveBeenCalledWith('/content?tab=drafts&record=post&business_id=shop&topic_id=topic')
  fireEvent.click(screen.getByText('跟进互动（1）'))
  expect(host.navigate).toHaveBeenCalledWith('/interactions?tab=messages&record=dm%261&business_id=shop&topic_id=other')
})

it('extracts local suggestions and explains unknown status without encouraging retries', () => {
  expect(suggestBusiness('我在杭州经营一家社区咖啡店，希望吸引附近的顾客')).toMatchObject({
    name: '社区咖啡店',
    audience: '附近的顾客'
  })
  expect(simpleProblem('TOOL_ERROR: Timeout')).toContain('核对')
  expect(simpleProblem('[TOOL_ERROR] ValueError: 封面样式无效：template')).toContain('重新选择封面')
  expect(simpleProblem('API 401')).toContain('重新连接')
})

it('writes the first draft in the current topic only after checking the model and receiving a click', async () => {
  const fresh = { ...state, businesses: [{ ...business, folder: null, name: '我的业务' }],
    topics: [{ ...state.topics[0], name: '未设置主题' }] }

  let configured = false

  const rest = vi.fn(async (path: string, options?: { method?: string }) => {
    if (path === '/workspaces') { return fresh }

    if (path.startsWith('/assistant/business-chat')) { return { ...primary, session_id: null } }

    if (path === '/blueprints?business_id=shop&topic_id=topic') {
      return { ...catalog(''), model_ready: configured }
    }

    if (path.startsWith('/operator/try-writing?') && options?.method === 'POST') {
      return { draft: 'sample' }
    }

    throw new Error(path)
  })

  render(<AssistantHome ctx={context(rest)} />)
  fireEvent.click(await screen.findByText('先试写一篇'))
  expect(await screen.findByText('连接 AI 服务')).toBeTruthy()
  expect(screen.queryByText('试写一篇')).toBeNull()
  configured = true
  fireEvent.click(screen.getByText('重新检查配置'))
  fireEvent.change(await screen.findByLabelText(/想写什么/), { target: { value: '家庭咖啡器具' } })
  fireEvent.click(screen.getByText('试写一篇'))
  fireEvent.click(await screen.findByText('打开试写草稿'))
  const writes = rest.mock.calls.filter(([, options]) => options?.method === 'POST')
  expect(writes).toEqual([['/operator/try-writing?business_id=shop&topic_id=topic', expect.objectContaining({
    owner, body: expect.objectContaining({ topic: '家庭咖啡器具', version: 4 })
  })]])
  expect(host.navigate).toHaveBeenCalledWith('/create?draft=sample&business_id=shop&topic_id=topic')
})

it('已有业务启动进入首页，不打开会话或执行计划',async()=>{
 const rest=vi.fn(async(path:string)=>path==='/workspaces'?state:primary)
 render(<AssistantHome ctx={context(rest)}/>)
 await waitFor(()=>expect(host.navigate).toHaveBeenCalledWith('/overview?business_id=shop&topic_id=topic'))
 expect(host.openSession).not.toHaveBeenCalled()
 expect(rest).toHaveBeenCalledTimes(2)
})
