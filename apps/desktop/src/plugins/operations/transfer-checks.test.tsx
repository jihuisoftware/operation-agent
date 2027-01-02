import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { DeliveryStatus } from './site-delivery-panel'
import { TransferChecks } from './transfer-checks'
import { $workspaces } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'one' }) } } }
})

const owner = { connectionId: 'local', profile: 'one' }
const active = host.state.requestOwner as WritableAtom<typeof owner>
const business = { id: 'shop', name: '店铺', archived: 0, paused: 1, category: '', account: 'slot', transfer_checks: { pending: 1, total: 1 } }

const record = { id: 'record', operation: 'publish', day: '2026-12-20', state: 'pending', title: '选豆指南',
  reference: '123456', topic: '咖啡', identified: 1, reviewed: '' }

afterEach(() => {
  cleanup()
  active.set(owner)
  $workspaces.set({})
})

it('matches a custom reply to the old inbox without sending or automatically settling it', async () => {
  const reference = 'fedcba9876543210'
  const item = { ...record, operation: 'site_reply', title: '', reference }
  const rest = vi.fn(async () => ({ items: [item], counts: { pending: 1 }, page: 0 }))
  const verify = vi.fn()

  render(<>
    <DeliveryStatus busy={false} delivery={{ state: 'unknown', reply: '周末开放', transfer_reference: reference }} verify={verify} />
    <TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />
  </>)
  fireEvent.click(screen.getByText('查看迁移记录'))
  await screen.findByText(/自定义网站回复 · 待核对/)
  expect(screen.getAllByText('回复核对编号 ' + reference)).toHaveLength(2)
  expect(screen.getByText(/请在原电脑的「消息处理」/)).toBeTruthy()
  expect(screen.queryByText('批准网页回复')).toBeNull()
  expect(rest).toHaveBeenCalledOnce()
  expect(verify).not.toHaveBeenCalled()
})

it('shows an imported draft hold without claiming publication or offering to resend', async () => {
  const item = { ...record, operation: 'draft_fill', state: 'held', title: '' }
  const rest = vi.fn(async () => ({ items: [item], counts: { held: 1 }, page: 0 }))
  render(<TransferChecks business={{ ...business, transfer_checks: { pending: 0, total: 1 } }}
    ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  await screen.findByText(/网页草稿填写 · 已保留防重记录/)
  expect(screen.getByText(/网站是否保存/)).toBeTruthy()
  expect(screen.queryByText('已提交')).toBeNull()
  expect(screen.queryByText('未提交')).toBeNull()
})

it('shows an already reported phone handoff without another outcome prompt', async () => {
  const trial = {...record, operation:'trial_handoff', platform:'coffee.example', state:'applied', reviewed:'2026-12-21'}
  const rest = vi.fn(async () => ({items:[trial], counts:{applied:1}, page:0}))

  render(<TransferChecks business={{...business, transfer_checks:{pending:0, total:1}}}
    ctx={{rest} as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  await screen.findByText(/手机试稿交接 · 已登记发布/)
  expect(screen.getByText(/核对编号 123456/)).toBeTruthy()
  expect(screen.getByText(/没有恢复试运营授权/)).toBeTruthy()
  expect(screen.queryByText('已在平台发布')).toBeNull()
  expect(screen.queryByText('确认未发且已清空')).toBeNull()
  expect(rest).toHaveBeenCalledTimes(1)
})

it.each(['已提交', '未提交'])('requires a separate confirmation for %s and never resumes a restored business', async outcome => {
  const state = outcome === '已提交' ? 'applied' : 'absent'

  const rest = vi.fn(async (path: string, options: { body?: { action: string } }) => {
    if (path === '/workspaces') { return { businesses: [business], accounts: [], topics: [] } }

    if (options.body?.action === 'resolve') {
      return { items: [{ ...record, state, reviewed: '2026-12-20' }], counts: { [state]: 1 }, page: 0 }
    }

    return { items: [record], counts: { pending: 1 }, page: 0 }
  })

  render(<TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('查看迁移记录'))
  await screen.findByText('选豆指南')
  fireEvent.click(screen.getByText(outcome))
  fireEvent.click(screen.getByText('取消'))
  expect(rest).toHaveBeenCalledOnce()
  fireEvent.click(screen.getByText(outcome))
  fireEvent.click(screen.getByText('确认记录结果'))
  await screen.findByText(/已人工核对/)
  expect(rest).toHaveBeenCalledWith('/workspaces/transfer-checks', {
    method: 'POST', owner, body: { action: 'resolve', id: 'record', business: 'shop', outcome: state, epoch: 7 }
  })
  expect(rest.mock.calls.map(([, options]) => options.body?.action).filter(Boolean)).toEqual(['list', 'resolve'])
})

it('requires a fresh handoff check and confirmation of cleared copies before marking a trial absent', async () => {
  const trial = {...record, operation:'trial_handoff', platform:'coffee.example', review:'old',can_clear:false}

  const rest = vi.fn(async (path:string, options: {body:{action:string}}) => {
    if (path === '/workspaces') {return {businesses:[business],accounts:[],topics:[]}}

    if (options.body.action === 'review_trial') {
      return {items:[{...trial, state:'absent', reviewed:'2026-12-21'}],counts:{absent:1},page:0}
    }

    return {items:[{...trial}],counts:{pending:1},page:0}
  })

  render(<TransferChecks business={business} ctx={{rest} as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  await screen.findByText(/手机试稿交接/)
  expect(screen.getByText(/coffee.example/)).toBeTruthy()
  expect(screen.queryByRole('button', {name:'未提交'})).toBeNull()
  expect(screen.queryByRole('button', {name:'确认未发且已清空'})).toBeNull()
  fireEvent.click(screen.getByRole('button', {name:'已在平台发布'}))
  expect(screen.getByText(/保留相同样稿的防重记录/)).toBeTruthy()
  fireEvent.click(screen.getByText('取消'))
  trial.can_clear = true
  trial.review = 'current'
  fireEvent.click(screen.getByText('刷新迁移记录'))
  fireEvent.click(await screen.findByRole('button',{name:'确认未发且已清空'}))
  expect(screen.getByText(/原电脑和手机.*接收应用/)).toBeTruthy()
  expect(rest).toHaveBeenCalledTimes(2)
  fireEvent.click(screen.getByRole('button',{name:'确认记录结果'}))
  await screen.findByText(/已人工核对/)
  expect(rest).toHaveBeenCalledWith('/workspaces/transfer-checks', {
    method:'POST',owner,body:{business:'shop',epoch:7,action:'review_trial',review:'current',id:'record',outcome:'absent'}
  })
})

it('does not display a late response in a replacement profile', async () => {
  let resolve!: (result: unknown) => void
  const rest = vi.fn(() => new Promise(done => { resolve = done }))
  render(<TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  active.set({ ...owner, profile: 'other' })
  await act(async () => resolve({ items: [record], counts: { pending: 1 }, page: 0 }))
  expect(screen.queryByText('选豆指南')).toBeNull()
})

it.each(['publish_layout', 'comment_layout'])('keeps %s separate from the action receipt and requires review', async operation => {
  const layout = { ...record, operation, identified: 0, title: '', review: 'current-review', awaiting_result: false }

  const rest = vi.fn(async (path: string, options: { body?: { action: string } }) => {
    if (path === '/workspaces') {return { businesses: [business], accounts: [], topics: [] }}

    if (options.body?.action === 'review_layout') {
      return { items: [{ ...layout, state: 'reviewed', reviewed: '2026-12-21' }], counts: { reviewed: 1 }, page: 0 }
    }

    return { items: [layout], counts: { pending: 1 }, page: 0 }
  })

  render(<TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  const open = await screen.findByRole('button', { name: '核对页面' })
  expect(screen.queryByRole('button', { name: '未提交' })).toBeNull()
  expect(screen.queryByText(/旧记录缺少目标/)).toBeNull()
  fireEvent.click(open)
  expect(screen.getByText(operation === 'publish_layout' ? /图文编辑页的发布控件/ : /原帖的评论输入框/)).toBeTruthy()
  expect(rest).toHaveBeenCalledOnce()
  fireEvent.click(screen.getByRole('button', { name: '确认页面可用' }))
  await screen.findByText(/页面已核对/)
  expect(rest).toHaveBeenCalledWith('/workspaces/transfer-checks', { method: 'POST', owner, body: {
    action: 'review_layout', business: 'shop', epoch: 7, id: 'record', review: 'current-review'
  } })
  expect(rest.mock.calls.map(([, options]) => options.body?.action).filter(Boolean)).toEqual(['list', 'review_layout'])
})

it('does not offer to resume a layout while the original result remains unknown', async () => {
  const rest = vi.fn(async () => ({
    items: [{ ...record, operation: 'comment_layout', awaiting_result: true, review: null }],
    counts: { pending: 1 }, page: 0
  }))

  render(<TransferChecks business={business} ctx={{ rest } as unknown as PluginContext} epoch={7} owner={owner} />)
  fireEvent.click(screen.getByText('查看迁移记录'))
  expect(await screen.findByText(/先核对同一编号的原动作/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '核对页面' })).toBeNull()
  expect(screen.queryByRole('button', { name: '未提交' })).toBeNull()
})
