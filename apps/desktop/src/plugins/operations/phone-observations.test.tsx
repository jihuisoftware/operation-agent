import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'
import { ObservationList, PhoneObservations } from './phone-observations'

afterEach(cleanup)
const props = { platform: '', source: '', openMessage: vi.fn(), refresh: vi.fn(), revision: 0 }
const entry = { id: 'mark', post: 'post123', comment: '', source: 'abcd1234', state: 'manual', received: '2026-12-19T00:00:00Z' }

it('loads mobile leads on demand, offers only matched messages and withdraws the specific reference', async () => {
  const rest = vi.fn(async (_path: string, options?: unknown) => options ? { state: 'withdrawn' } : ({
    review: 'a'.repeat(64),
    items: [{ ...entry, phone: 1, sequence: 4 }, { ...entry, id: 'two', comment: 'abc', state: 'linked', message: 'original',
      phone: 2, sequence: 8 }],
    next: null
  }))

  render(<PhoneObservations {...props} ctx={{ rest } as unknown as PluginContext} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  await screen.findByText(/缺少评论编号/)
  expect(screen.getAllByText('查看原消息')).toHaveLength(1)
  fireEvent.click(screen.getByText('查看原消息'))
  expect(props.openMessage).toHaveBeenCalledWith('original')
  expect(screen.queryByText(/abcd1234/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '撤回线索 · 手机 2 · 线索 8' }))
  expect(screen.getByRole('dialog').textContent).toContain('评论 abc')
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '撤回线索 · 手机 1 · 线索 4' }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  await waitFor(() => expect(props.refresh).toHaveBeenCalled())
  expect(rest).toHaveBeenLastCalledWith('/messages/phone-observations', {
    method: 'POST', body: { action: 'withdraw', id: 'mark', review: 'a'.repeat(64) }
  })
})

it('discards an open withdrawal confirmation when switching owners', async () => {
  const rest = vi.fn(async () => ({ items: [entry], next: null }))
  const ctx = { rest } as unknown as PluginContext
  const view = render(<PhoneObservations {...props} ctx={ctx} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  fireEvent.click(await screen.findByRole('button', { name: /撤回线索/ }))
  expect(screen.getByRole('dialog')).toBeTruthy()
  const next = { rest: vi.fn(async () => ({ items: [], next: null })) } as unknown as PluginContext
  view.rerender(<PhoneObservations {...props} ctx={next} />)
  await screen.findByText(/暂无手机线索/)
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(rest).toHaveBeenCalledTimes(1)
})

it('closes a legacy record on a lost withdrawal response until an explicit refresh', async () => {
  const rest = vi.fn().mockResolvedValueOnce({ items: [entry], next: null }).mockResolvedValueOnce(null)
    .mockResolvedValueOnce({ items: [], next: null })

  const ctx = { rest } as unknown as PluginContext
  const refresh = vi.fn()
  const view = render(<PhoneObservations {...props} ctx={ctx} refresh={refresh} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  fireEvent.click(await screen.findByRole('button', { name: /撤回线索/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  await screen.findByText(/撤回结果尚未确认/)
  expect(rest.mock.calls[1][1].body).toEqual({ action: 'withdraw', id: entry.id })
  expect(screen.queryByRole('button', { name: /撤回线索/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '刷新手机线索' }))
  expect(refresh).toHaveBeenCalledOnce()
  view.rerender(<PhoneObservations {...props} ctx={ctx} refresh={refresh} revision={1} />)
  await screen.findByText(/暂无手机线索/)
  expect(rest.mock.calls.filter(([, request]) => request?.method === 'POST')).toHaveLength(1)
})

it('does not render a late response from the previous owner or show mobile leads on another platform', async () => {
  let finish!: () => void
  const before = { rest: vi.fn(() => new Promise(resolve => { finish = () => resolve({ items: [entry] }) })) } as unknown as PluginContext
  const next = { rest: vi.fn(async () => ({ items: [] })) } as unknown as PluginContext
  const view = render(<PhoneObservations {...props} ctx={before} />)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  await waitFor(() => expect(before.rest).toHaveBeenCalled())
  view.rerender(<PhoneObservations {...props} ctx={next} />)
  await screen.findByText(/暂无手机线索/)
  await act(async () => { finish() })
  expect(screen.queryByText(/post123/)).toBeNull()
  view.rerender(<PhoneObservations {...props} ctx={next} platform="zhihu" />)
  expect(screen.queryByText(/手机线索 · 小红书/)).toBeNull()
})

it.each([true, false])('records a phone reply only after checking the original comment, acknowledged=%s', async acknowledged => {
  let done = false

  const row = () => ({
    id: 'comment', kind: 'reply', account: 'shop', target: 'native', text: '几点开门？',
    revision: done ? '3:' : '2:', state: done ? 'handled' : 'manual', flow_state: done ? 'done' : 'generate',
    created:'2026-11-26T01:00:00Z', observations: [{surface:'android',phone:1,sequence:2,received:'2026-11-26T01:00:00Z'}],
    phone_reply: done ? undefined : { post:'note',comment:'native',review:'approved-snapshot' },
    reason: done ? '用户登记已在手机回复' : ''
  })

  const writes: unknown[] = []

  const rest = vi.fn(async (path: string, request?: {method?: string; body?: unknown}) => {
    if (request?.method === 'POST') {
      writes.push([path, request.body])
      done = true

      return acknowledged ? {state:'handled',message:'comment'} : null
    }

    return path === '/messages/comment' ? row() : { total: 1, items: [row()], next: null }
  })

  render(<MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&record=comment']}>
    <MessagePage ctx={{rest,storage:{get:() => null}} as unknown as PluginContext} /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: '登记手机已回复' }))
  const dialog = screen.getByRole('dialog')
  expect(dialog.textContent).toContain('几点开门？')
  expect(dialog.textContent).toContain('shop')
  expect(dialog.textContent).toContain('native')
  fireEvent.click(screen.getByRole('button', {name:'取消'}))
  expect(writes).toEqual([])
  fireEvent.click(screen.getByRole('button', {name:'登记手机已回复'}))
  fireEvent.click(screen.getByRole('button', {name:'确认已回复并办结'}))

  if (!acknowledged) {
    await screen.findByText(/手机回复登记结果未确认/)
    expect(screen.queryByRole('button', {name:'登记手机已回复'})).toBeNull()
    fireEvent.click(screen.getByRole('button', {name:'重新读取原消息'}))
  }

  await screen.findByText(/处理原因 · 用户登记已在手机回复/)
  expect(writes).toEqual([['/messages/phone-observations', {action:'record_reply',message:'comment',review:'approved-snapshot'}]])
  expect(screen.queryByRole('button', {name:'登记手机已回复'})).toBeNull()
})

it('assigns one exact phone and requires another confirmation before returning to the web', async () => {
  const first = {phone:1,sequence:7,review:'first'}
  const second = {phone:2,sequence:8,review:'second'}
  const writes: unknown[] = []
  let state = 'review_approved'

  const row = () => ({
    id:'native', platform:'xiaohongshu', kind:'reply', target:'abc', account:'shop', text:'几号上新？',
    revision:state, state, created:entry.received,
    flow_state:state === 'review_approved' ? 'execute' : state === 'phone_assigned' ? 'tracking' : 'generate',
    phone_reply: { post:'post123', comment:'abc', review:'done-' + state,
      ...(state === 'phone_assigned' ? {assigned:{...second,review:'release'}} : {choices:[first,second]}) }
  })

  const rest = vi.fn(async (path:string, request?:{method?:string; body?:{action:string}}) => {
    if (request?.method === 'POST') {
      writes.push([path,request.body])
      state = request.body?.action === 'assign_reply' ? 'phone_assigned' : 'phone_returned'

      return {state,message:'native'}
    }

    return path === '/messages/native' ? row() : {total:1,items:[row()],next:null}
  })

  render(<MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&record=native']}>
    <MessagePage ctx={{rest,storage:{get:() => null}} as unknown as PluginContext} /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button',{name:'交给手机 2 回复'}))
  expect(screen.getByRole('dialog').textContent).toContain('线索 8')
  fireEvent.click(screen.getByRole('button',{name:'取消'}))
  expect(writes).toEqual([])
  fireEvent.click(screen.getByRole('button',{name:'交给手机 2 回复'}))
  fireEvent.click(screen.getByRole('button',{name:'确认交给手机 2'}))
  fireEvent.click(await screen.findByRole('button',{name:'确认未发并交还网页'}))
  expect(screen.queryByRole('button',{name:'立刻执行'})).toBeNull()
  expect(screen.queryByRole('button',{name:'交给手机 1 回复'})).toBeNull()
  expect(screen.getByRole('dialog').textContent).toContain('手机 2')
  fireEvent.click(screen.getByRole('button',{name:'确认已核实未回复'}))
  await screen.findByRole('button',{name:'生成 AI 方案'})
  expect(writes).toEqual([
    ['/messages/phone-observations',{action:'assign_reply',message:'native',review:'second'}],
    ['/messages/phone-observations',{action:'return_reply',message:'native',review:'release'}]
  ])
})

it.each([true, false])('keeps the reply with the phone after an inconclusive comparison (disconnected %s)', async disconnected => {
  let state = 'ready'
  const writes: unknown[] = []

  const row = () => ({
    id:'c1', kind:'reply', target:'comment', platform:'xiaohongshu', account:'shop', text:'几号上新？',
    revision:'4:',state:'phone_assigned',flow_state:'tracking',created:entry.received,
    phone_reply:{post:'post123',comment:'comment',review:state,assigned:{phone:2,sequence:8,
      previewed:true,displayed:true,review:'release',web_check:{state,disconnected,review:state === 'checking' ? undefined : 'check-' + state}}}
  })

  const rest = vi.fn(async (path:string, request?:{method?:string;body?:unknown}) => {
    if (request?.method === 'POST') {
      writes.push([path, request.body])
      state = 'checking'

      return {message:'c1',state}
    }

    return path === '/messages/c1' ? row() : {total:1,items:[row()],next:null}
  })

  render(<MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&record=c1']}>
    <MessagePage ctx={{rest,storage:{get:() => null}} as unknown as PluginContext} /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button',{name:'网页只读核对回复'}))
  expect(screen.getByRole('dialog').textContent).toContain('不会发送')
  expect(writes).toEqual([])
  fireEvent.click(screen.getByRole('button',{name:'确认只读核对'}))
  const refresh = await screen.findByRole('button',{name:'刷新核对结果'})
  expect(screen.queryByRole('button',{name:'确认未发并交还网页'})).toBeNull()
  state = 'unknown'
  fireEvent.click(refresh)
  await screen.findByText(disconnected ? /窗口已断开/ : /网页尚未确认相同回复/)
  expect(screen.queryByRole('button',{name:'立刻执行'})).toBeNull()
  expect(writes).toEqual([['/messages/phone-observations',{action:'verify_reply',message:'c1',review:'check-ready'}]])
  fireEvent.click(screen.getByRole('button',{name:'网页只读核对回复'}))
  fireEvent.click(screen.getByRole('button',{name:'确认只读核对'}))
  await screen.findByRole('button',{name:'刷新核对结果'})
  expect(writes.at(-1)).toEqual(['/messages/phone-observations',{action:'verify_reply',message:'c1',review:'check-unknown'}])
})

it('shows the same reported phone reply on both linked leads', async () => {
  const items = [1, 2].map(phone => ({ ...entry, id:String(phone), state:'linked', comment:'123', message:'comment',
    phone, sequence:phone, reply_state:'phone' }))

  const rest = vi.fn(async () => ({items}))
  render(<PhoneObservations {...props} ctx={{rest} as unknown as PluginContext}/>)
  fireEvent.click(screen.getByText(/手机线索 · 小红书/))
  expect(await screen.findAllByText(/已登记手机回复/)).toHaveLength(2)
  expect(screen.queryByRole('button', {name:'登记手机已回复'})).toBeNull()
})

it('shows web and phone provenance without offering an additional reply', () => {
  render(<ObservationList items={[{ surface: 'web', received: entry.received },
    { surface: 'android', source: entry.source, received: entry.received }]} />)
  expect(screen.getByText(/网页通知/)).toBeTruthy()
  expect(screen.getByText(/手机分享 abcd1234/)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

it('keeps two same-prefix phones distinct on the original notification', () => {
  render(<ObservationList items={[{ surface: 'web', received: entry.received },
    { surface: 'android', source: entry.source, phone: 2, sequence: 8, received: entry.received },
    { surface: 'android', source: entry.source, phone: 3, sequence: 9, received: entry.received }]} />)
  expect(screen.queryByText(/abcd1234/)).toBeNull()
  expect(screen.getByText(/手机 2 · 线索 8/)).toBeTruthy()
  expect(screen.getByText(/手机 3 · 线索 9/)).toBeTruthy()
})
