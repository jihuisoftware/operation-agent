import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { MessagePage } from './message-page'

const site = 'manual-' + '1'.repeat(32)

afterEach(cleanup)

function view(readOnly = false, stale = false) {
  const row = {
    id: 'inbound',
    kind: 'reply',
    platform: site,
    platform_name: '茶站',
    state: 'manual',
    text: '介绍一下春茶吧',
    account: 'user',
    action_id: '',
    flow_state: null,
    read_only: readOnly,
    owner_topic: '茶',
    revision: '1:'
  }

  const writes: unknown[] = []

  const rest = vi.fn(async (route: string, options?: { body?: { operation: string } }) => {
    if (route.startsWith('/messages?')) {
      const query = new URLSearchParams(route.split('?')[1])
      const items = !query.get('state') || query.get('state') === row.state ? [{ ...row }] : []

      return { items, total: items.length, page: 1, total_pages: 1 }
    }

    if (route === '/messages/inbound') {
      if (options?.body) {
        writes.push(options.body)
        const taken = options.body.operation === 'take'
        row.state = taken ? 'working' : 'handled'
        row.revision = taken ? '2:' : '3:'

        if (stale) {
          throw Error('stale')
        }

        return { ok: true }
      }

      return { ...row }
    }

    return { items: [] }
  })

  const ctx = { rest, storage: { get: vi.fn(), set: vi.fn() } } as unknown as PluginContext

  render(
    <MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&platform=' + site]}>
      <MessagePage ctx={ctx} />
    </MemoryRouter>
  )

  return { writes, rest }
}

it('自定义站点评论仅在本地接手和办结，按处理进度过滤，取消不写入', async () => {
  const { writes, rest } = view()
  const filters = await screen.findByRole('navigation', { name: '本站评论进度' })
  fireEvent.click(within(filters).getByText('待接手'))
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.includes('state=manual'))).toBe(true))
  fireEvent.click(await screen.findByText('介绍一下春茶吧'))
  fireEvent.click(await screen.findByRole('button', { name: '接手这条评论' }))
  expect(writes).toEqual([{ operation: 'take', revision: '1:' }])
  const finish = await screen.findByRole('button', { name: '标记本地已处理' })
  expect(screen.queryByText('生成方案')).toBeNull()
  fireEvent.click(finish)
  fireEvent.click(await screen.findByRole('button', { name: '取消' }))
  expect(writes).toHaveLength(1)
  fireEvent.click(finish)
  fireEvent.click(await screen.findByRole('button', { name: '确认办结' }))
  await screen.findByText('已在本地办结，未通过应用发送回复。')
  expect(writes).toEqual([
    { operation: 'take', revision: '1:' },
    { operation: 'handle', revision: '2:' }
  ])
  fireEvent.click(within(filters).getByText('已处理'))
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.includes('state=handled'))).toBe(true))
  await screen.findByRole('button', { name: /介绍一下春茶吧/ })
  fireEvent.change(screen.getByLabelText('来源'), { target: { value: 'reaction' } })
  expect(screen.queryByRole('navigation', { name: '本站评论进度' })).toBeNull()
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.includes('source=reaction&state=&'))).toBe(true))
})

it('其他主题只能查看，不提供任何本地处理按钮', async () => {
  const { writes } = view(true)
  fireEvent.click(await screen.findByText('介绍一下春茶吧'))
  await screen.findByText(/此消息由「茶」处理/)
  expect(screen.queryByText('接手这条评论')).toBeNull()
  expect(writes).toHaveLength(0)
})

it('本地处理响应丢失后要求重读，不自动重试', async () => {
  const { writes } = view(false, true)
  fireEvent.click(await screen.findByText('介绍一下春茶吧'))
  fireEvent.click(await screen.findByText('接手这条评论'))
  fireEvent.click(await screen.findByText('重新读取原消息'))
  await screen.findByText('标记本地已处理')
  expect(writes).toHaveLength(1)
})

it('抖音的定时拟稿在消息列表提示复核，复核只写入本地草稿', async () => {
  const row = {
    id: 'drafted', platform: 'douyin', kind: 'reply', state: 'manual', text: '读者问周六开放吗',
    draft_state: 'suggested', account: 'user', revision: '1:', action_id: '', flow_state: null
  }
  const writes: unknown[] = []

  const rest = vi.fn(async (path: string, options?: { body?: unknown }) => {
    if (path === '/messages/drafted') {
      if (options?.body) {
        writes.push(options.body)
        return { ok: true }
      }

      return { ...row, site_reply: { state: 'suggested', review: 'v', text: '周六会开放。' } }
    }
    return { items: [row], total: 1, page: 1, total_pages: 1 }
  })
  const ctx = { rest, storage: { get: vi.fn(), set: vi.fn() } } as unknown as PluginContext
  render(
    <MemoryRouter initialEntries={['/interactions?tab=messages&source=reply&platform=douyin']}>
      <MessagePage ctx={ctx} />
    </MemoryRouter>
  )
  fireEvent.click(await screen.findByRole('button', { name: /草稿待复核/ }))
  const editor = await screen.findByRole('textbox', { name: '回复草稿' })
  fireEvent.change(editor, { target: { value: '周六十点开放。' } })
  fireEvent.click(screen.getByRole('button', { name: '复核并保存' }))
  await waitFor(() => expect(writes).toEqual([{ operation: 'site_review', revision: '1:', review: 'v', text: '周六十点开放。' }]))
  expect(screen.queryByRole('button', { name: '发送' })).toBeNull()
})
