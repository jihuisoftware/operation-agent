import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { AttentionPage } from './attention-page'

afterEach(cleanup)

it('pins failed history to the overview day and shows the full reason', async () => {
  const rest = vi.fn(async () => ({ items: [{ id: 'r', stage: 'content', started: '2026-11-26T08:00:00Z', detail: '来源已撤回' }], total: 1 }))
  render(<MemoryRouter initialEntries={['/cron?tab=history&day=2026-11-26']}>
    <AttentionPage ctx={{ rest } as unknown as PluginContext} kind="failed_today" />
  </MemoryRouter>)
  await screen.findByText('来源已撤回')
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/attention/failed_today?before=0&day=2026-11-26'))
})

it('opens the scoped origin without changing the action or sending a request', async () => {
  const {host} = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host,'navigate').mockImplementation(() => {})

  const rest = vi.fn(async () => ({total:1,next:null,items:[{
    id:'f-action',kind:'follow',created:'2026-11-26T08:00:00Z',state:'unknown',target_name:'粉丝',
    timing: { seconds: 420, first_check_seconds: null },
    evidence:'平台未返回确认',origin:{tab:'messages',source:'follow',record:'msg',business_id:'b',topic_id:'t'}
  }]}))

  try {
    render(<MemoryRouter initialEntries={['/cron?tab=history&historyView=operations.unverified']}>
      <AttentionPage ctx={{rest} as unknown as PluginContext} kind="unverified"/></MemoryRouter>)
    await screen.findByText(/已等待 7 分钟/)
    expect(screen.getByText(/尚无首次核对时间/)).toBeTruthy()
    fireEvent.click(await screen.findByRole('button',{name:'查看原记录'}))
    expect(navigate).toHaveBeenCalledWith('/interactions?tab=messages&source=follow&record=msg&business_id=b&topic_id=t')
    expect(rest.mock.calls).toHaveLength(1)
  } finally { navigate.mockRestore() }
})

it('从跨日清单核对原动作，翻页和跳转不提交操作或泄露私信', async () => {
  const { host } = await import('@hermes/plugin-sdk')
  const navigate = vi.spyOn(host,'navigate').mockImplementation(() => {})
  const scope = {business_id:'b',topic_id:'t'}
  const action = {id:'a&1',kind:'comment',created:'2026-11-24T03:00:00Z',day:'2026-11-24',state:'submitted',cursor:3}

  const rest = vi.fn(async(path:string)=>path.includes('before=3')
    ? {scope,day:'2026-11-26',items:[{kind:'dm',state:'unknown',created:action.created,day:action.day,cursor:1}],total:2,next:null}
    : {scope,day:'2026-11-26',items:[action],total:2,next:3})

  try {
    render(<MemoryRouter initialEntries={['/cron?tab=history&historyView=operations.unverified&carryover=2026-11-26&business_id=b&topic_id=t']}>
      <AttentionPage ctx={{rest} as unknown as PluginContext} kind="unverified" /></MemoryRouter>)
    await screen.findByText(/主动评论.*2026-11-24/)
    expect(screen.getByText(/2026-11-26 之前/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button',{name:'核对原动作'}))
    expect(navigate).toHaveBeenLastCalledWith('/cron?tab=history&historyView=operations.unverified&record=a%261&business_id=b&topic_id=t')
    fireEvent.click(screen.getByRole('button',{name:'更早记录'}))
    fireEvent.click(await screen.findByRole('button',{name:'前往私信核对'}))
    expect(navigate).toHaveBeenLastCalledWith('/interactions?tab=direct&business_id=b&topic_id=t')
    expect(screen.queryByText(/重新执行|重新发布|核对原动作/)).toBeNull()
    expect(rest.mock.calls).toEqual([['/attention/carryover?before=0&day=2026-11-26'],['/attention/carryover?before=3&day=2026-11-26']])
  } finally {
    navigate.mockRestore()
  }
})

it('收到其他主题的跨日清单时拒绝显示或打开记录',async()=>{
  const rest=vi.fn(async()=>({
    scope:{business_id:'b',topic_id:'unrelated'},day:'2026-11-26',total:1,
    items:[{cursor:1,id:'old',kind:'comment',day:'2026-11-24',state:'unknown'}],next:null
  }))

  render(<MemoryRouter initialEntries={['/cron?tab=history&historyView=operations.unverified&carryover=2026-11-26&business_id=b&topic_id=t']}>
    <AttentionPage ctx={{rest} as unknown as PluginContext} kind="unverified"/></MemoryRouter>)
  expect(await screen.findByRole('alert')).toBeTruthy()
  expect(screen.queryByRole('button',{name:'核对原动作'})).toBeNull()
})
