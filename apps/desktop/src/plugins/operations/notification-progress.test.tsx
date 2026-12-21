import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it.each(['unarmed', 'armed', 'lost-response'])('requires an operator decision before stopping a plan (%s)', async mode => {
  const eligible = mode !== 'armed'
  const requests: unknown[] = []

  const row = {id:'lost', kind:'reply', state:'review_queued', flow_state:'executing', revision:'7:',
    text:'还有吗？', proposal:{actions:['like','reply'], reply:'还有', reason:'测试'}}

  const rest = vi.fn(async (path:string, args?:{method?:string;body?:unknown}) => {
    if (path !== '/messages/lost') {return {items:[],total:0,page:1,total_pages:1}}

    if (args?.method === 'POST') {
      requests.push(args.body)

      if (mode === 'lost-response') {throw new Error('no response')}

      return {ok:true}
    }

    return requests.length ? {...row,state:'review_pending',flow_state:'review'} :
      {...row,lost_window:{fence:19,review:eligible?'approval':null}}
  })

  const ctx = {rest,storage:{get:() => null}} as unknown as PluginContext
  render(<MemoryRouter initialEntries={['/interactions?tab=messages&record=lost']}>
    <MessagePage ctx={ctx} />
  </MemoryRouter>)

  if (!eligible) {
    await screen.findByText(/无法排除已经提交/)
    expect(screen.queryByRole('button',{name:'结束本次准备'})).toBeNull()
    expect(requests).toEqual([])

    return
  }

  fireEvent.click(await screen.findByRole('button',{name:'结束本次准备'}))
  expect(screen.getByRole('dialog').textContent).toContain('重新审核')
  expect(requests).toEqual([])
  fireEvent.click(screen.getByRole('button',{name:'确认结束准备'}))

  if (mode === 'lost-response') {
    await screen.findByText(/结束结果未确认/)
    expect(screen.queryByRole('button', {name:'结束本次准备'})).toBeNull()
    fireEvent.click(screen.getByRole('button',{name:'重新读取原消息'}))
  }

  await screen.findByRole('button',{name:'审核通过'})
  expect(screen.queryByRole('button',{name:'立刻执行'})).toBeNull()
  expect(requests).toEqual([{operation:'stop_preparation',revision:'7:',review:'approval'}])
})

it('refreshes active steps outside the current page and stops after the receipt', async () => {
  vi.useFakeTimers()

  const row = {id:'busy', kind:'reply', target:'comment1', account:'shop', revision:'4:', text:'有货吗？',
    flow_state:'executing',state:'review_queued',proposal:{actions:['like','reply'], reply:'有货', reason:'测试'}}

  let reads = 0

  const rest = vi.fn(async (path: string, options?:{method?:string}) => {
    expect(options?.method).not.toBe('POST')

    if (path !== '/messages/busy') {return {items:[],total:0,page:1,total_pages:1}}

    reads++

    return reads === 1 ? {...row, review_steps:{like:'confirmed',reply:'permitted'}} :
      {...row, revision:'5:',flow_state:'verify',state:'review_verify',review_steps:{like:'confirmed',reply:'pending'}}
  })

  const ctx = {rest, storage:{get:() => null}} as unknown as PluginContext

  render(<MemoryRouter initialEntries={['/interactions?tab=messages&record=busy']}>
    <MessagePage ctx={ctx} />
  </MemoryRouter>)
  await act(async () => {await vi.advanceTimersByTimeAsync(1)})

  const progress = () => screen.getByRole('list',{name:'本次审批的执行进度'}).textContent
  expect(progress()).toContain('点赞评论 · 已核验')
  expect(progress()).toContain('回复评论 · 已取得许可，等待回执')
  await act(async () => {await vi.advanceTimersByTimeAsync(5000)})
  expect(progress()).toContain('点赞评论 · 已核验')
  expect(progress()).toContain('回复评论 · 结果待核对')
  expect(screen.getByRole('button',{name:'重新核验'})).toBeTruthy()
  expect(screen.queryByRole('button',{name:'重新执行'})).toBeNull()
  expect(screen.queryByRole('button',{name:'立刻执行'})).toBeNull()
  await act(async () => {await vi.advanceTimersByTimeAsync(10000)})
  expect(reads).toBe(2)
})
