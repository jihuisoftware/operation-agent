import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'

const site = 'manual-' + '2'.repeat(32)
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const question = '能讲讲摘茶的时间吗？'
const generated = '下周会分享采摘日历。'
const final = '已经记下这个选题，谢谢！'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function renderInbox(start = 'available', readOnly = false, reason = '', canSend = false, sendBlocked = '',
  quota?: { day: string; used: number; limit: number }, previous?: { reference: string; proof: string }) {
  const copy = vi.fn(async () => {})
  vi.stubGlobal('hermesDesktop', { writeClipboard: copy })
  const writes: Record<string, unknown>[] = []
  let state = start
  let text = generated
  let copyWait: Promise<void> | undefined
  let lost = false

  const row = {
    id: 'notice',
    kind: 'reply',
    account: 'actor',
    text: question,
    platform: site,
    platform_name: '茶站',
    state: 'manual',
    revision: '2:',
    flow_state: null,
    read_only: readOnly,
    owner_topic: '茶事',
    action_id: ''
  }

  const ctx = {
    storage: { get: vi.fn(), set: vi.fn() },
    rest: vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
      if (path.startsWith('/messages?')) {
        return { items: [row], total: 1, page: 1, total_pages: 1 }
      }

      if (path !== '/messages/notice') {
        return { items: [] }
      }

      const body = options?.body

      if (!body) {
        return {
          ...row,
          site_reply: { state, can_send: canSend, send_blocked: sendBlocked, shared_reply_quota: quota, previous_reply: previous,
            text: state === 'available' ? '' : text, review: 'proof-' + state, reason }
        }
      }

      writes.push(body)

      if (body.operation === 'site_copy') {
        await copyWait

        return { text }
      }

      if (body.operation === 'site_suggest') {
        state = 'suggested'
      }

      if (body.operation === 'site_review') {
        state = 'reviewed'
        text = String(body.text)
      }

      if (body.operation === 'site_discard') {
        state = 'available'
      }

      if (lost) {
        throw Error('lost response')
      }

      return { ok: true }
    })
  } as unknown as PluginContext

  const view = render(
    <MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&platform=' + site]}>
      <MessagePage ctx={ctx} />
    </MemoryRouter>
  )

  return {
    writes,
    copy,
    view,
    hold: (value: Promise<void>) => {
      copyWait = value
    },
    disconnect: () => {
      lost = true
    }
  }
}

it('评论经单独确认进入拟稿，改字复核后才能复制，始终不调用批准或执行', async () => {
  const { writes, copy } = renderInbox()
  fireEvent.click(await screen.findByText(question))
  await click('请助手拟回复')
  const consent = await screen.findByRole('dialog')
  expect(consent.textContent).toContain('模型')
  fireEvent.click(within(consent).getByText('取消'))
  expect(writes).toEqual([])
  await click('请助手拟回复')
  fireEvent.change(await screen.findByLabelText('可公开的补充事实'), { target: { value: '下周分享日历' } })
  await click('确认仅拟稿')
  const input = await screen.findByDisplayValue(generated)
  expect(screen.queryByText('复制已复核回复')).toBeNull()
  fireEvent.change(input, { target: { value: final } })
  await click('复核并保存')
  await click('复制已复核回复')
  await waitFor(() => expect(copy).toHaveBeenCalledWith(final))
  expect(writes).toEqual([
    { operation: 'site_suggest', revision: '2:', review: 'proof-available', confirmed: true, fact: '下周分享日历' },
    { operation: 'site_review', revision: '2:', review: 'proof-suggested', text: final },
    { operation: 'site_copy', revision: '2:', review: 'proof-reviewed' }
  ])
  expect(screen.getByText('接手这条评论')).toBeTruthy()
})

it('复制回执晚于页面关闭时不改剪贴板', async () => {
  const { writes, copy, hold, view } = renderInbox('reviewed')
  let release!: () => void
  hold(
    new Promise<void>(resolve => {
      release = resolve
    })
  )
  fireEvent.click(await screen.findByText(question))
  await click('复制已复核回复')
  await waitFor(() => expect(writes).toHaveLength(1))
  view.unmount()
  await act(async () => {
    release()
  })
  expect(copy).not.toHaveBeenCalled()
})

it('拟稿响应丢失后只重新读取，不二次调用模型', async () => {
  const { writes, disconnect } = renderInbox()
  disconnect()
  fireEvent.click(await screen.findByText(question))
  await click('请助手拟回复')
  await click('确认仅拟稿')
  await click('重新查看拟稿')
  await screen.findByDisplayValue(generated)
  expect(writes).toHaveLength(1)
})

it('跨主题只读时即使旧响应带草稿也不显示', async () => {
  renderInbox('reviewed', true)
  fireEvent.click(await screen.findByText(question))
  await screen.findByText(/由「茶事」处理/)
  expect(screen.queryByText(generated)).toBeNull()
  expect(screen.queryByText('复制已复核回复')).toBeNull()
})

it('用量达到上限时仍能人工接手', async () => {
  const { writes } = renderInbox('available', false, '达到当前主题每日 Token 预算')
  fireEvent.click(await screen.findByText(question))
  await screen.findByText(/每日 Token 预算/)
  expect(screen.queryByText('请助手拟回复')).toBeNull()
  expect(screen.getByText('接手这条评论')).toBeTruthy()
  expect(writes).toHaveLength(0)
})

it('信息不足时须补充事实并重新确认，不允许把核实问题当回复复制', async () => {
  const { writes } = renderInbox('question')
  fireEvent.click(await screen.findByText(question))
  await click('补充事实再拟稿')
  const confirm = await screen.findByRole('button', { name: '确认仅拟稿' })
  expect(confirm.hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('可公开的补充事实'), { target: { value: '验证码 234608' } })
  expect(confirm.hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('可公开的补充事实'), { target: { value: '周末开放' } })
  expect(writes).toHaveLength(0)
  fireEvent.click(confirm)
  await screen.findByDisplayValue(generated)
  expect(writes).toEqual([
    { operation: 'site_suggest', revision: '2:', review: 'proof-question', confirmed: true, fact: '周末开放' }
  ])
})

it('修改已复核草稿使正在返回的复制结果失效', async () => {
  const { writes, copy, hold } = renderInbox('reviewed')
  let release!: () => void
  hold(
    new Promise<void>(resolve => {
      release = resolve
    })
  )
  fireEvent.click(await screen.findByText(question))
  await click('复制已复核回复')
  await waitFor(() => expect(writes).toHaveLength(1))
  fireEvent.change(screen.getByLabelText('回复草稿'), { target: { value: '改过的新稿' } })
  await act(async () => {
    release()
  })
  expect(copy).not.toHaveBeenCalled()
  expect(screen.queryByText('复制已复核回复')).toBeNull()
})

it('原文、目标账号与回复须再次核对，取消不提交，编辑后隐藏批准按钮', async () => {
  const {writes} = renderInbox('reviewed', false, '', true)
  fireEvent.click(await screen.findByText(question))
  await click('批准网页回复')
  const dialog = await screen.findByRole('dialog')
  expect(dialog.textContent).toContain('茶站 · actor')
  expect(dialog.textContent).toContain(question)
  expect(dialog.textContent).toContain(generated)
  await click('取消')
  expect(writes).toEqual([])
  const editor = screen.getByRole('textbox', {name:'回复草稿'})
  fireEvent.change(editor,{target:{value:'尚未复核'}})
  expect(screen.queryByRole('button',{name:'批准网页回复'})).toBeNull()
  fireEvent.change(editor,{target:{value:generated}})
  await click('批准网页回复')
  expect(screen.getByRole('button', {name:'确认发送一次'})).toHaveProperty('disabled',true)
  fireEvent.click(screen.getByRole('checkbox', {name:/确认尚未回复/}))
  await click('确认发送一次')
  await waitFor(()=>expect(writes).toEqual([{operation:'site_send',confirmed:true,review:'proof-reviewed',revision:'2:'}]))
})

it.each([1, 2])('在复核草稿旁显示共享额度，用满后不提供批准入口（已用 %i 条）', async used => {
  const { writes } = renderInbox('reviewed', false, '', true, '', { day: '2027-01-02', used, limit: 2 })
  fireEvent.click(await screen.findByText(question))
  const usage = await screen.findByText(/账号共享回复额度/)
  expect(usage.textContent).toContain(`2027-01-02 · 已用 ${used} / 2 条`)
  expect(!!screen.queryByRole('button', { name: '批准网页回复' })).toBe(used < 2)
  expect(screen.getByRole('button', { name: '复制已复核回复' })).toBeTruthy()
  fireEvent.change(screen.getByLabelText('回复草稿'), { target: { value: '正在修改' } })
  expect(screen.queryByText(/账号共享回复额度/)).toBeNull()
  expect(writes).toEqual([])
})

it('重加网站后按原编号只读核对，断线不自动重试或提交当前草稿', async () => {
  const { writes, disconnect } = renderInbox('reviewed', false, '', true, '', undefined,
    { reference: '1234567890abcdef', proof: 'original' })

  fireEvent.click(await screen.findByText(question))
  expect(await screen.findByText(/回复核对编号 1234567890abcdef/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '批准网页回复' })).toBeNull()
  fireEvent.change(screen.getByLabelText('回复草稿'), { target: { value: '尚未保存的稿件' } })
  disconnect()
  await click('只读核对原回复')
  await screen.findByText('重新读取核对进度')
  expect(writes).toEqual([{ operation: 'site_recover', revision: '2:', review: 'proof-reviewed', proof: 'original' }])
})

it('接管期间保留复核草稿并明确提示重新核对，旧批准按钮不可用', async () => {
  const { writes } = renderInbox('reviewed', false, '', true, '网页正在人工接管，自动网页操作已暂停')
  fireEvent.click(await screen.findByText(question))
  expect(await screen.findByText(/重新打开原通知/)).toBeTruthy()
  expect(screen.getByRole('textbox', { name: '回复草稿' })).toHaveProperty('value', generated)
  expect(screen.getByRole('button', { name: '复制已复核回复' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: '批准网页回复' })).toBeNull()
  expect(writes).toEqual([])
})
