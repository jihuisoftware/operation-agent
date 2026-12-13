import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { BusinessChat } from './business-chat'
import { AssistantCards } from './assistant-cards'
import { $workspaces, ownerKey } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async original => ({
  ...(await original<typeof import('@hermes/plugin-sdk')>()),
  host: {
    state: { requestOwner: { get: () => ({ connectionId: 'remote', profile: 'work' }) } },
    profileRoutes: vi.fn(),
    newChat: vi.fn(),
    openSession: vi.fn(),
    navigate: vi.fn()
  },
  useChatSurface: () => ({ storedId: 'main', connectionId: 'remote', profile: 'work', busy: false })
}))
const owner = { connectionId: 'remote', profile: 'work' }
const route = { ...owner, targetProfile: 'work', mode: 'remote' as const }
const business = { id: 'shop', name: '咖啡店', account: 'account', archived: 0, paused: 0, category: '' }
const info = { name: business.name, business: business.id, epoch: 5, assistant: { name: '小夏' }, read_only: false }
const selected = { business_id: 'shop', topic_id: 'beans' }

beforeEach(() => {
  vi.mocked(host.profileRoutes).mockResolvedValue([route])
  $workspaces.set({
    [ownerKey(owner)]: {
      catalog: {
        current_business_id: business.id,
        run_epoch: 5,
        businesses: [business],
        accounts: [],
        topics: [{ id: 'beans', business_id: business.id, name: '选豆', archived: 0 }]
      },
      selected
    }
  })
})
afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.resetAllMocks()
})

it('opens the same primary conversation on repeat, with no additional new conversation', async () => {
  const rest = vi
    .fn()
    .mockResolvedValueOnce({ ...info, session_id: null })
    .mockResolvedValue({ ...info, session_id: 'tip' })
  render(<BusinessChat owner={owner} ctx={{ rest } as unknown as PluginContext} business={business} sidebar />)
  const open = screen.getByRole('button', { name: '咖啡店 · 业务会话' })
  fireEvent.click(open)
  fireEvent.click(open)
  await waitFor(() => expect(host.newChat).toHaveBeenCalledOnce())
  expect(host.newChat).toHaveBeenCalledWith(
    route,
    expect.objectContaining({
      reuseOpenOrigin: true,
      firstMessage: expect.objectContaining({
        origin: expect.objectContaining({ preparePath: '/assistant/prepare?kind=business&business=shop' })
      })
    })
  )
  fireEvent.click(open)
  await waitFor(() => expect(host.openSession).toHaveBeenCalledWith('tip', { route, profile: 'work' }))
  expect(host.newChat).toHaveBeenCalledOnce()
})

it('discards a delayed response after changing the selected topic', async () => {
  let finish!: (response: unknown) => void
  const rest = vi.fn(
    () =>
      new Promise(resolve => {
        finish = resolve
      })
  )
  render(<BusinessChat owner={owner} ctx={{ rest } as unknown as PluginContext} business={business} />)
  fireEvent.click(screen.getByText('业务会话'))
  await waitFor(() => expect(rest).toHaveBeenCalled())
  await act(async () => {
    $workspaces.set({
      [ownerKey(owner)]: { ...$workspaces.get()[ownerKey(owner)], selected: { business_id: 'another', topic_id: 'b' } }
    })
    finish({ ...info, session_id: 'tip' })
  })
  expect(host.newChat).not.toHaveBeenCalled()
  expect(host.openSession).not.toHaveBeenCalled()
})

it('searches a stopped business transcript without selecting or starting it', async () => {
  const rest = vi.fn().mockResolvedValue({
    items: [
      { role: 'user', content: '旧业务原话' },
      { role: 'assistant', content: '周六营业' }
    ],
    more: false
  })
  render(
    <BusinessChat
      owner={owner}
      ctx={{ rest } as unknown as PluginContext}
      business={{ ...business, id: 'old', paused: 1 }}
    />
  )
  fireEvent.click(screen.getByText('查看会话记录'))
  expect(await screen.findByText('周六营业')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('搜索已加载的消息'), { target: { value: '营业' } })
  expect(screen.queryByText('旧业务原话')).toBeNull()
  expect(rest).toHaveBeenCalledWith('/assistant/business-history?business=old&offset=0', { owner })
  expect(host.newChat).not.toHaveBeenCalled()
  expect(host.openSession).not.toHaveBeenCalled()
  expect($workspaces.get()[ownerKey(owner)]?.selected).toEqual(selected)
})

it('uses the business task revision and the report’s own topic in chat', async () => {
  const rest = vi
    .fn()
    .mockResolvedValue({
      identity: info,
      pending: [],
      receipts: [],
      plan: {
        ...selected,
        reports: [{ id: 'report', topic: '新品', topic_id: 'new' }],
        tasks: [
          {
            ...selected,
            id: 'today',
            topic: '选豆',
            status: 'review',
            revision: 4,
            label: '今日选题',
            window: ['08:00', '10:00'],
            instruction: '准备稿件'
          }
        ]
      }
    })
  render(<AssistantCards ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText('查看新品日报'))
  expect(host.navigate).toHaveBeenCalledWith('/overview?tab=reports&record=report&business_id=shop&topic_id=new')
  fireEvent.click(screen.getByText('处理待决定事项（1）'))
  fireEvent.click(screen.getByText('批准执行'))
  await waitFor(() =>
    expect(rest).toHaveBeenCalledWith(
      '/operator/tasks/today?business_id=shop&topic_id=beans',
      expect.objectContaining({
        owner,
        body: expect.objectContaining({ target_topic: 'beans', epoch: 5, revision: 4, action: 'approve' })
      })
    )
  )
})
