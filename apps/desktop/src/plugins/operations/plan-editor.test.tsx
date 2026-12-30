import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { initialPlan, selectMode } from './plan-config'
import { PlanEditor } from './plan-editor'
import { business, catalog } from './plan-fixtures'
import { PlanForm } from './plan-form'
import type { Policy } from './types'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return {
    ...sdk,
    host: {
      state: { model: atom(''), requestOwner: atom({ connectionId: 'local', profile: 'one' }) },
      navigate: vi.fn()
    }
  }
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})
beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.setPointerCapture ??= () => undefined
  Element.prototype.releasePointerCapture ??= () => undefined
  Element.prototype.scrollIntoView ??= () => undefined
})
const owner = { connectionId: 'local', profile: 'one' }

it('edits the topic directly and browses industry examples without applying the industry', async () => {
  const initial = catalog('原主题')
  initial.policy.business_theme = 'custom'
  initial.policy.business_subtype = '社区咖啡'
  initial.templates.push(business)
  const changed = vi.fn()

  function Harness() {
    const [policy, setPolicy] = useState(initial.policy)

    return <PlanForm catalog={initial} change={next => { changed(next); setPolicy(next) }} policy={policy} />
  }

  render(<Harness />)
  const input = screen.getByRole('textbox', { name: '你想做什么内容？' }) as HTMLInputElement
  expect(input.value).toBe('原主题')
  const summary = screen.getByText('从模板找灵感')
  expect(summary.closest('details')?.open).toBe(false)
  fireEvent.click(summary)
  fireEvent.keyDown(screen.getByRole('combobox', { name: '行业模板' }), { key: 'ArrowDown' })
  fireEvent.click(await screen.findByRole('option', { name: business.title }))
  expect(changed).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '生产流程' }))
  expect(input.value).toBe('生产流程')
  expect(changed.mock.lastCall?.[0]).toMatchObject({ business_theme: 'custom', business_subtype: '社区咖啡' })
  fireEvent.change(input, { target: { value: '精密零件加工' } })
  fireEvent.click(screen.getByRole('button', { name: '应用到当前业务' }))
  expect(changed.mock.lastCall?.[0]).toMatchObject({ topic: '精密零件加工', business_theme: business.id })
})

it.each([false, true])('starts from content without account prerequisites, with daily edits: %s', async editDaily => {
  const initial = catalog('机械零件加工')
  initial.version = 0
  initial.policy.inbox_interval = 180
  initial.model_ready = false
  initial.policy.allowed = { publish: true, comment: true, reply: true, dm: true, follow: false }

  const rest = vi.fn(async (path: string, options?: any) => {
    if (path === '/quick-start') {
      return { run: null, steps: [] }
    }

    if (path === '/blueprints/preview') {
      return {
        ...options.body,
        changes: [],
        blocking: [],
        readiness: {
          publish: { selected: true, ready: false, reasons: ['登录账号', '上传获授权图片'], action: '/accounts' }
        }
      }
    }

    return initial
  })

  render(<PlanEditor ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('更多设置'))
  expect((await screen.findByRole('tab', { name: '运营内容' })).getAttribute('aria-selected')).toBe('true')
  expect(screen.getByRole('button', { name: '连接模型' })).toBeTruthy()
  expect(screen.getByRole('textbox', { name: '你想做什么内容？' }).closest('details')).toBeNull()
  expect(screen.getByText('从模板找灵感').closest('details')?.open).toBe(false)
  expect(screen.queryByRole('combobox', { name: '网页操作方式' })).toBeNull()
  await waitFor(() => expect(screen.getByRole('button', { name: '开始运营' }).hasAttribute('disabled')).toBe(false))

  if (editDaily) {
    fireEvent.mouseDown(screen.getByRole('tab', { name: '日常操作' }), { button: 0 })
    expect(screen.getByText(/新计划预览.*收件间隔 3 小时/)).toBeTruthy()
    const method = screen.getByRole('combobox', { name: '网页操作方式' })
    expect(method.textContent).toBe('普通模式')
    fireEvent.keyDown(method, { key: 'ArrowDown' })
    fireEvent.click(await screen.findByRole('option', { name: '混合模式' }))
    fireEvent.mouseDown(screen.getByRole('tab', { name: '运营内容' }), { button: 0 })
  }

  const start = screen.getByRole('button', { name: '开始运营' })
  await waitFor(() => expect(start.hasAttribute('disabled')).toBe(false))
  expect(screen.getByText(/上传获授权图片/)).toBeTruthy()
  fireEvent.click(start)
  fireEvent.click(start)
  await screen.findByText(/每日运营已启用/)
  const calls = rest.mock.calls.filter(([path, options]) => path === '/quick-start' && options?.method === 'POST')
  expect(calls).toHaveLength(1)
  const request = calls[0][1]
  expect(request.owner).toEqual(owner)
  expect(request.body.request_id).toBeTruthy()
  expect(request.body).toMatchObject({
    start: true,
    version: 0,
    policy: { ...(editDaily ? { publish_method: 'hybrid' } : {}), modules: { analytics: true, industry: true, publish: false, comments: false, dm: false, follow: false }, limits: { source: 3 } }
  })
})

it('simple and detailed edits preserve saved values, and Profile switching drops the old draft', async () => {
  const initial = catalog('已保存主题')
  initial.policy.modules.research = true
  initial.policy.knowledge = ['真实知识']
  initial.policy.rss_sources = ['https://example.org/feed']

  const rest = vi.fn(async (path: string, options?: any) => {
    if (path === '/quick-start') {
      return { run: null, steps: [] }
    }

    if (path === '/blueprints/preview') {
      return {
        ...options.body,
        changes: [{ field: 'topic', before: '已保存主题', after: options.body.policy.topic }],
        blocking: [],
        readiness: {}
      }
    }

    return {
      ...initial,
      policy: { ...initial.policy, topic: options?.owner.profile === 'two' ? '另一份主题' : '已保存主题' }
    }
  })

  const ctx = { rest } as unknown as PluginContext
  const view = render(<PlanEditor ctx={ctx} owner={owner} />)
  fireEvent.click(await screen.findByText('更多设置'))
  await screen.findByLabelText('你想做什么内容？')
  fireEvent.change(screen.getByLabelText('你想做什么内容？'), { target: { value: '修改主题' } })
  const save = screen.getByRole('button', { name: '保存设置' })
  await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
  fireEvent.click(save)
  await screen.findByText(/将更新以下已保存配置/)
  fireEvent.click(save)
  await screen.findByText(/已保存，可继续/)
  const sent = rest.mock.calls.find(([path, options]) => path === '/quick-start' && options?.method === 'POST')![1]
  expect(sent.body.policy).toMatchObject({
    topic: '修改主题',
    knowledge: ['真实知识'],
    rss_sources: ['https://example.org/feed'],
    limits: { source: 3 },
    allowed: initial.policy.allowed
  })
  view.rerender(<PlanEditor ctx={ctx} owner={{ ...owner, profile: 'two' }} />)
  fireEvent.click(await screen.findByText('更多设置'))
  await waitFor(() => expect((screen.getByLabelText('你想做什么内容？') as HTMLInputElement).value).toBe('另一份主题'))
  expect(screen.queryByText(/将更新以下已保存配置/)).toBeNull()
})

it('previews the topic schedule and distinguishes edits from the saved policy', async () => {
  const server = catalog('社区咖啡')
  Object.assign(server.policy, { work_start: '09:15', work_end: '18:45', draft_goal: 4, inbox_interval: 120, timezone: 'UTC' })

  const rest = vi.fn(async (path: string, options?: { body?: { policy: Policy } }) => {
    if (path === '/blueprints/preview') {return { changes: [], blocking: [] }}

    if (path === '/quick-start') {server.policy = options!.body!.policy}

    return structuredClone(server)
  })

  render(<PlanEditor ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('更多设置'))
  const topic = await screen.findByRole('textbox', { name: '你想做什么内容？' })
  fireEvent.change(topic, { target: { value: '手冲指南' } })
  fireEvent.mouseDown(screen.getByRole('tab', { name: '日常操作' }), { button: 0 })
  const saved = await screen.findByText(/修改预览.*09:15–18:45.*UTC.*每日新稿目标 4 篇.*收件间隔 2 小时/)
  expect(saved).toBeTruthy()
  fireEvent.click(screen.getByText('时区与截止日期'))
  const interval = screen.getByLabelText('收件间隔（分钟）')
  expect((interval as HTMLInputElement).value).toBe('120')
  fireEvent.change(interval, { target: { value: '45' } })
  expect(screen.getByText(/修改预览.*收件间隔 45 分钟/)).toBeTruthy()
  const save = screen.getByRole('button', { name: '保存设置' })
  await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
  fireEvent.click(save)
  expect(await screen.findByText(/已保存设置.*收件间隔 45 分钟/)).toBeTruthy()
  expect(server.policy).toMatchObject({ topic: '手冲指南', inbox_interval: 45 })
  expect(rest.mock.calls.filter(([path]) => path === '/quick-start')).toHaveLength(1)
})

it('keeps unsaved keyword and review inputs when switching tabs and saves the review independently', async () => {
  const server = catalog('咖啡')
  server.policy.modules.research = true

  const rest = vi.fn(async (path: string, options?: { method?: string; body?: { policy: Policy } }) => {
    if (path === '/review-policy') {return { mode: 'manual', threshold: 72, revision: 1 }}

    if (path === '/blueprints/preview') {return { changes: [], blocking: [] }}

    if (path === '/quick-start') {server.policy = options!.body!.policy}

    return structuredClone(server)
  })

  render(<PlanEditor ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('更多设置'))
  const content = await screen.findByRole('tab', { name: '运营内容' })
  const daily = screen.getByRole('tab', { name: '日常操作' })
  const topic = screen.getByRole('textbox', { name: '你想做什么内容？' })
  fireEvent.change(topic, { target: { value: '咖啡豆' } })
  fireEvent.click(screen.getByText('从模板找灵感'))
  fireEvent.click(screen.getByText('内容来源'))
  fireEvent.change(screen.getByRole('textbox', { name: '手动添加关键词' }), { target: { value: '未添加的词' } })
  fireEvent.keyDown(daily, { key: 'Enter' })
  fireEvent.click(await screen.findByText('稿件审核'))
  fireEvent.change(await screen.findByRole('combobox', { name: '审核模式' }), { target: { value: 'score' } })
  fireEvent.change(screen.getByRole('spinbutton', { name: '自动放行门槛' }), { target: { value: 88 } })
  fireEvent.mouseDown(content, { button: 0 })
  expect(screen.getByText('从模板找灵感').closest('details')?.open).toBe(true)
  expect((screen.getByRole('textbox', { name: '手动添加关键词' }) as HTMLInputElement).value).toBe('未添加的词')
  expect(rest.mock.calls.some(([path]) => path === '/quick-start' || path === '/plan/control')).toBe(false)
  const save = screen.getByRole('button', { name: '保存设置' })
  await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
  fireEvent.click(save)
  await screen.findByText(/已保存，可继续/)
  expect(server.policy.keywords).not.toContain('未添加的词')
  expect(rest.mock.calls.some(([path, options]) => path === '/review-policy' && options?.method === 'PUT')).toBe(false)
  fireEvent.mouseDown(daily, { button: 0 })
  expect((screen.getByRole('spinbutton', { name: '自动放行门槛' }) as HTMLInputElement).value).toBe('88')
  fireEvent.click(screen.getByRole('button', { name: '保存审核策略' }))
  expect(rest).toHaveBeenCalledWith('/review-policy', expect.objectContaining({
    method: 'PUT', body: { mode: 'score', threshold: 88, expected_revision: 1 }
  }))
})

it('never reapplies defaults or increases permissions when opening an old plan', () => {
  const old = catalog('特定主题')
  old.policy.modules.research = true
  old.policy.knowledge = ['业务事实']
  expect(initialPlan(old)).toEqual(old.policy)
  const changed = selectMode(initialPlan(old), 'automatic')
  expect(changed.allowed).toEqual(old.policy.allowed)
  expect(changed.limits).toEqual(old.policy.limits)
  expect(changed.knowledge).toEqual(['业务事实'])
})

it.each([true, null])('does not prompt to connect based on an empty chat selection (backend %s)', ready => {
  const initial = catalog()
  initial.model_ready = ready
  render(<PlanForm catalog={initial} change={vi.fn()} policy={initial.policy} />)
  expect(screen.queryByRole('button', { name: '连接模型' })).toBeNull()
})

it.each(['提交超时', '读回失败'])('replays the same save after %s, disables a saved plan and gives the next edit a fresh ID', async failure => {
  const server = catalog('原主题')
  const initialVersion = server.version
  interface SaveBody { version: number; policy: Policy; start: boolean; request_id: string }
  const posts: SaveBody[] = []
  let failOnce = true

  const rest = vi.fn(async (path: string, options?: { body?: SaveBody }) => {
    if (path === '/blueprints/preview') {
      return { version: options!.body!.version, changes: [], blocking: [], readiness: {} }
    }

    if (path === '/quick-start') {
      const body = structuredClone(options!.body!)
      posts.push(body)
      const receipt = posts.slice(0, -1).find(prior => prior.request_id === body.request_id)

      if (receipt) {
        expect(body).toEqual(receipt)
      } else {
        expect(body.version).toBe(server.version)
        server.policy = body.policy
        server.version++
      }

      if (failOnce && failure === '提交超时') {
        failOnce = false
        throw new Error(failure)
      }

      return { version: server.version }
    }

    if (path === '/blueprints' && posts.length && failOnce) {
      failOnce = false
      throw new Error(failure)
    }

    return structuredClone(server)
  })

  render(<PlanEditor ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  fireEvent.click(await screen.findByText('更多设置'))
  const input = await screen.findByLabelText('你想做什么内容？')
  const save = screen.getByRole('button', { name: '保存设置' }) as HTMLButtonElement

  const clickSave = async () => {
    await waitFor(() => expect(save.disabled).toBe(false))
    fireEvent.click(save)
  }

  fireEvent.click(await screen.findByText('运行条件'))
  await screen.findByRole('region', { name: '运行条件' })
  expect(save.disabled).toBe(true)
  fireEvent.change(input, { target: { value: '第一次修改' } })
  await clickSave()
  expect((await screen.findByRole('alert')).textContent).toContain(failure === '提交超时' ? '避免重复提交' : failure)
  await clickSave()
  await screen.findByText(/已保存，可继续/)
  await screen.findByRole('region', { name: '运行条件' })
  expect(save.disabled).toBe(true)
  fireEvent.click(save)
  expect(posts).toHaveLength(2)
  expect(posts[1]).toEqual(posts[0])

  fireEvent.change(input, { target: { value: '第二次修改' } })
  await clickSave()
  await screen.findByText(/已保存，可继续/)
  expect(posts).toHaveLength(3)
  expect(posts[2].request_id).not.toBe(posts[0].request_id)
  expect(posts[2].version).toBe(initialVersion + 1)
  expect(server.policy.topic).toBe('第二次修改')
})
