import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AndroidDraft, AndroidReplyDraft, ReceiveMark } from './android-draft'

it('shows only approved reply metadata, then refreshes the list without dispatching twice', async () => {
  const item = {id:'d'.repeat(64),revision:'a'.repeat(64),phone:2,sequence:7,post:'note',title:'小红书 · 账号 shop · 评论 c1'}
  const rest = vi.fn().mockResolvedValueOnce({items:[item]}).mockResolvedValueOnce({items:[]})
  const send = vi.fn(async () => undefined)
  render(<AndroidReplyDraft account="slot" busy={false} ctx={{rest} as unknown as PluginContext} epoch={4} send={send}/>)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button',{name:'预览已审核的评论回复'}))
  await screen.findByText(/手机 2 · 线索 7/)
  expect(rest).toHaveBeenCalledWith('/workspaces/phone-draft',{method:'POST',body:{action:'reply_list',account:'slot',epoch:4}})
  fireEvent.click(screen.getByRole('button',{name:'传到接手手机预览一次'}))
  await screen.findByText(/暂无可预览的回复/)
  expect(send).toHaveBeenCalledExactlyOnceWith({id:item.id,revision:item.revision,reply:true})
})

it('offers a receipt-only check for a pending reply, without reopening the original send button', async () => {
  const item = {id:'d'.repeat(64),revision:'a'.repeat(64),phone:2,sequence:7,post:'note',title:'小红书 · 账号 shop · 评论 c1'}
  const rest = vi.fn().mockResolvedValueOnce({items:[], pending:[item]}).mockResolvedValueOnce({items:[]})
  const send = vi.fn(async () => undefined)
  render(<AndroidReplyDraft account="slot" busy={false} ctx={{rest} as unknown as PluginContext} epoch={4} send={send}/>)
  fireEvent.click(screen.getByRole('button',{name:'预览已审核的评论回复'}))
  const check = await screen.findByRole('button',{name:'只核对手机显示回执'})
  expect(screen.queryByRole('button',{name:'传到接手手机预览一次'})).toBeNull()
  fireEvent.click(check)
  await screen.findByText(/暂无可预览的回复/)
  expect(send).toHaveBeenCalledExactlyOnceWith({id:item.id,revision:item.revision,reply:true,receipt:true})
})

afterEach(cleanup)

it('only reads a shared mark on request and shows the original preview version', () => {
  const receive = vi.fn()
  render(<ReceiveMark busy={false} receive={receive} version="abc12345" />)
  expect(screen.getByText(/abc12345/)).toBeTruthy()
  expect(receive).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '接收手机修改建议' }))
  expect(receive).toHaveBeenCalledOnce()
})

it('selects a revision on demand and sends no manuscript or attachment over renderer IPC', async () => {
  const send = vi.fn()
  const content_revision = 'a'.repeat(64)

  const rest = vi.fn(async (path: string) => path.includes('before=4') ? {
    compact: true, content: [{ id: 'older', title: '旧稿', content_revision }]
  } : {
    compact: true, next: '4', content: [{ id: 'one', title: '海边书店', content_revision, excerpt: '仅列表摘要', asset_ids: ['photo'] }]
  })

  render(<AndroidDraft busy={false} ctx={{ rest } as unknown as PluginContext} send={send} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('在手机预览稿件'))
  const select = await screen.findByLabelText('待审核稿件')
  const preview = screen.getByRole('button', { name: '在手机预览文字' })

  expect((preview as HTMLButtonElement).disabled).toBe(true)
  fireEvent.change(select, { target: { value: 'one' } })
  fireEvent.click(preview)
  expect(send.mock.calls).toEqual([[{ id: 'one', revision: content_revision }]])
  fireEvent.click(screen.getByText('更早稿件'))
  await screen.findByText('旧稿 · aaaaaaaa')
  expect((screen.getByRole('button', { name: '在手机预览文字' }) as HTMLButtonElement).disabled).toBe(true)
  expect(rest.mock.calls.every(([path]) => path.startsWith('/library/content?filter=drafts&compact=true'))).toBe(true)
})
