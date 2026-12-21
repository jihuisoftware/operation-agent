import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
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
