import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'

const site = 'manual-' + 'b'.repeat(32)
const comment = '这周有茶会吗？'
const reply = '有的，周六上午十点开始。'
const at = '2026-12-27T07:30:00Z'
const noted = '我在网站看到了自己发出的原回复。'
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
afterEach(cleanup)

function setup(start = 'manual', observed?: string) {
  let state = start
  let counter = 1
  let lost = false
  let result = ''
  const calls: Record<string, unknown>[] = []

  const row = () => ({
    id: 'one',
    platform: site,
    account: 'reader',
    text: comment,
    kind: 'reply',
    action_id: '',
    state,
    revision: String(counter),
    flow_state: null
  })

  const rest = vi.fn(async (path: string, options?: { body: Record<string, unknown> }) => {
    if (path.startsWith('/messages?')) {
      return { items: [row()], total: 1, page: 1, total_pages: 1 }
    }

    if (path !== '/messages/one') {
      return { items: [] }
    }

    const input = options?.body

    if (!input) {
      const phase = state === 'site_checking' ? 'checking' : state === 'working' ? 'suggested' : 'reviewed'

      const offer = {
        state: phase,
        text: reply,
        review: 'proof-' + counter,
        reported_at: at,
        can_report: phase === 'reviewed',
        observation: observed ? { state: observed, at } : undefined
      }

      return {
        ...row(),
        site_reply: state === 'handled' ? undefined : offer,
        site_results: result ? [{ result, at, note: noted, reported_at: at }] : []
      }
    }

    calls.push(input)

    if (input.operation === 'site_attempt') {
      state = 'site_checking'
    }

    if (input.operation === 'site_conclude') {
      result = String(input.result)
      state = result === 'not_sent' ? 'working' : 'handled'
    }

    counter++

    if (lost) {
      throw Error('disconnected')
    }

    return { ok: true }
  })

  const ctx = { rest, storage: { get: vi.fn(), set: vi.fn() } } as unknown as PluginContext
  render(
    <MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&platform=' + site]}>
      <MessagePage ctx={ctx} />
    </MemoryRouter>
  )

  return {
    calls,
    rest,
    disconnect: () => {
      lost = true
    }
  }
}

it('登记手动尝试必须确认原评论和已复核文本，结果不明时只提供核对', async () => {
  const { calls } = setup()
  fireEvent.click(await screen.findByText(comment))
  await click('已尝试回复，转待核对')
  const prompt = screen.getByRole('dialog')
  expect(prompt.textContent).toContain(reply)
  expect(prompt.textContent).toContain(comment)
  await click('取消')
  expect(calls).toHaveLength(0)
  await click('已尝试回复，转待核对')
  await click('确认登记')
  await screen.findByRole('button', { name: '记录核对结论' })
  expect(calls).toEqual([{ operation: 'site_attempt', review: 'proof-1', revision: '1', confirmed: true }])

  for (const name of ['复制已复核回复', '放弃草稿', '接手这条评论', '标记本地已处理', '请助手拟回复']) {
    expect(screen.queryByText(name)).toBeNull()
  }

  await click('记录核对结论')
  const save = screen.getByRole('button', { name: '确认结论' })
  expect(save.hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('核对依据'), { target: { value: noted } })
  expect(save.hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('核对结果'), { target: { value: 'replied' } })
  fireEvent.click(save)
  await screen.findByText(noted)
  expect(calls[1]).toEqual({
    operation: 'site_conclude',
    revision: '2',
    review: 'proof-2',
    confirmed: true,
    result: 'replied',
    note: noted
  })
  expect(screen.queryByText('记录核对结论')).toBeNull()
})

it('登记响应丢失后只读回当前状态，明确未发出后须重新复核', async () => {
  const { calls, disconnect } = setup()
  fireEvent.click(await screen.findByText(comment))
  await click('已尝试回复，转待核对')
  disconnect()
  await click('确认登记')
  await click('重新读取核对进度')
  await click('记录核对结论')
  fireEvent.change(screen.getByLabelText('核对结果'), { target: { value: 'not_sent' } })
  fireEvent.change(screen.getByLabelText('核对依据'), { target: { value: '验证码 205310' } })
  expect(screen.getByRole('button', { name: '确认结论' }).hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('核对依据'), { target: { value: '平台记录明确显示没有提交。' } })
  await click('确认结论')
  await click('重新读取核对进度')
  await screen.findByText('复核并保存')
  expect(screen.queryByText('复制已复核回复')).toBeNull()
  expect(calls.map(x => x.operation)).toEqual(['site_attempt', 'site_conclude'])
})

it('网站待核对有独立筛选', async () => {
  const { rest } = setup('site_checking')
  await click('回复待核对')
  await screen.findByText(comment)
  expect(rest.mock.calls.some(([path]) => path.includes('state=site_checking'))).toBe(true)
})

it('观察到本人回复时只允许人工办结或停止，不能选择未发出', async () => {
  setup('site_checking', 'matched')
  fireEvent.click(await screen.findByText(comment))
  await screen.findByText(/网页回复与已复核文字一致/)
  await click('记录核对结论')
  expect(screen.queryByRole('option', { name: /确认未发出/ })).toBeNull()
  expect(screen.getByRole('option', { name: /我已核对本人回复/ })).toBeTruthy()
})
