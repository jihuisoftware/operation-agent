import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'

const site = 'manual-' + '4'.repeat(32)
const message = '春茶什么时候采摘？'
const answer = '计划四月采摘春茶。'
const revised = '多数茶园会在四月采摘。'
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
afterEach(cleanup)

function setup(saved = false, working = false) {
  const row = {
    id: 'custom',
    platform: site,
    kind: 'reply',
    state: working ? 'working' : 'manual',
    text: message,
    platform_name: '茶园',
    revision: '2:',
    account: 'tea',
    action_id: '',
    flow_state: null
  }

  let draft = ''
  let prior = saved ? answer : ''
  let until = ''
  let lost = false
  let wait: Promise<void> | undefined
  const writes: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path.startsWith('/messages?')) {
      return { items: [row], total: 1, page: 1, total_pages: 1, site_answers: 1 }
    }

    const body = options?.body

    if (path === '/messages/custom') {
      if (!body) {
        return {
          ...row,
          site_reply: {
            state: draft ? 'reviewed' : 'available',
            reason: draft ? '' : '达到当前主题每日 Token 预算',
            review: draft ? 'edited' : 'new',
            text: draft,
            answer: {
              review: prior ? 'previous' : 'empty',
              day: '2026-12-26',
              text: prior || undefined,
              valid_until: until
            }
          }
        }
      }

      writes.push(body)

      if (body.operation === 'site_remember') {
        prior = draft
        until = String(body.valid_until)
      } else if (['site_reuse', 'site_author'].includes(String(body.operation))) {
        draft = String(body.text)
      } else {
        throw Error('unrequested operation')
      }

      return { ok: true }
    }

    if (path.startsWith('/messages/site-answers')) {
      if (body) {
        writes.push(body)
        prior = ''

        if (lost) {
          throw Error('lost')
        }

        return { ok: true }
      }

      await wait

      return {
        account: 'tea',
        page: 1,
        pages: 1,
        total: prior ? 1 : 0,
        items: prior
          ? [
              {
                question: message,
                text: prior,
                uses: 4,
                edited: 1,
                revision: 'revision',
                withdraw: 'remove',
                saved: '2026-12-25T12:00:00Z',
                valid_until: until,
                expired: false
              }
            ]
          : []
      }
    }

    return { items: [] }
  })

  const ctx = { rest, storage: { get: vi.fn(), set: vi.fn() } } as unknown as PluginContext

  const view = render(
    <MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&platform=' + site]}>
      <MessagePage ctx={ctx} />
    </MemoryRouter>
  )

  return {
    view,
    writes,
    rest,
    lose: () => {
      lost = true
    },
    pause: (promise: Promise<void>) => {
      wait = promise
    }
  }
}

it('额度用完时可手写本条回复，另行确认后才记住答复和有效期', async () => {
  const { writes } = setup()
  fireEvent.click(await screen.findByText(message))
  await click('手写回复')
  fireEvent.change(screen.getByLabelText('本条回复'), { target: { value: '验证码 236711' } })
  expect(screen.getByRole('button', { name: '复核并保存到本条' }).hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('本条回复'), { target: { value: answer } })
  await click('复核并保存到本条')
  await click('记住本站答复')
  expect(writes).toEqual([{ operation: 'site_author', revision: '2:', review: 'new', text: answer, confirmed: true }])
  const dialog = screen.getByRole('dialog')
  expect(dialog.textContent).toContain('登录账号')
  expect(dialog.textContent).toContain(message)
  expect(dialog.textContent).toContain(answer)
  fireEvent.change(within(dialog).getByLabelText('有效至'), { target: { value: '2027-01-15' } })
  await click('确认记住')
  await screen.findByText(/已记住/)
  expect(writes[1]).toEqual({
    operation: 'site_remember',
    revision: '2:',
    review: 'edited',
    answer_review: 'empty',
    valid_until: '2027-01-15',
    confirmed: true
  })
  expect(writes).toHaveLength(2)
})

it('旧答复可以修改，新改文只用于当前评论，不能自动覆盖', async () => {
  const { writes } = setup(true)
  fireEvent.click(await screen.findByText(message))
  await click('使用本站答复')
  expect(screen.queryByText('复制已复核回复')).toBeNull()
  await click('取消')
  expect(writes).toEqual([])
  await click('使用本站答复')
  fireEvent.change(await screen.findByDisplayValue(answer), { target: { value: revised } })
  await click('复核并保存到本条')
  await screen.findByText('复制已复核回复')
  expect(writes).toEqual([
    {
      operation: 'site_reuse',
      review: 'new',
      revision: '2:',
      text: revised,
      confirmed: true,
      answer_review: 'previous'
    }
  ])
  await click('更新本站答复')
  const dialog = screen.getByRole('dialog')
  expect(dialog.textContent).toContain(answer)
  expect(dialog.textContent).toContain(revised)
  await click('取消')
  expect(writes).toHaveLength(1)
  fireEvent.change(screen.getByLabelText('回复草稿'), { target: { value: '另一份未确认改文' } })
  expect(screen.queryByText('更新本站答复')).toBeNull()
})

it('查看和撤回独立于原消息，回执丢失后只能重读', async () => {
  const { writes, lose } = setup(true)
  await click('本站答复')
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByText(answer)
  expect(dialog.textContent).toContain('复用 4 次')
  expect(dialog.textContent).toContain('改写 1 次')
  await click('撤回')
  await click('取消')
  expect(writes).toEqual([])
  lose()
  await click('撤回')
  await click('确认撤回')
  await click('重新查看本站答复')
  await screen.findByText('本站还没有记住的答复。')
  expect(writes).toEqual([{ platform: site, revision: 'revision', withdraw: 'remove', confirmed: true }])
})

it('关闭答复列表时丢弃迟到内容', async () => {
  const { pause, rest } = setup(true)
  let finish!: () => void
  pause(
    new Promise<void>(resolve => {
      finish = resolve
    })
  )
  await click('本站答复')
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.startsWith('/messages/site-answers'))).toBe(true))
  await click('关闭答复列表')
  await act(async () => {
    finish()
  })
  expect(screen.queryByText(answer)).toBeNull()
})

it('人工接手后支持手写和逐条复用，不恢复模型入口', async () => {
  const { writes } = setup(true, true)
  fireEvent.click(await screen.findByText(message))
  await screen.findByText('标记本地已处理')
  expect(screen.queryByText('请助手拟回复')).toBeNull()
  expect(screen.getByText('手写回复')).toBeTruthy()
  await click('使用本站答复')
  await click('复核并保存到本条')
  await screen.findByDisplayValue(answer)
  expect(writes.map(request => request.operation)).toEqual(['site_reuse'])
})
