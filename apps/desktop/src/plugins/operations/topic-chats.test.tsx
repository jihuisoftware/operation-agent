import type * as SDK from '@hermes/plugin-sdk'
import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { TopicChats } from './topic-chats'

vi.mock('@hermes/plugin-sdk', async original => ({
  ...await original<typeof SDK>(),
  host: { newChat: vi.fn(), openSession: vi.fn(), profileRoutes: vi.fn() }
}))

afterEach(() => { cleanup(); vi.resetAllMocks() })

const route = { connectionId: 'remote', mode: 'remote' as const, profile: 'work', targetProfile: 'work' }
const scope = { business_id: 'shop', topic_id: 'coffee' }
const chat = { id: 'root', session_id: 'tip', title: '文案修改', updated_at: 15 }

function show(rest: PluginContext['rest'], archived = false) {
  vi.mocked(host.profileRoutes).mockResolvedValue([route])
  render(<TopicChats archived={archived} ctx={{ rest } as PluginContext} label="门店 / 冷萃" owner={route} scope={scope} />)
  fireEvent.click(screen.getByRole('button', { name: '主题对话' }))
}

it('starts separate drafts at the clicked topic and keeps the same create intent on retry', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/business-folder?') ? {folder:'/srv/shop'} : {items:[],archived:false})
  vi.mocked(host.newChat).mockRejectedValueOnce(new Error('网络不可用'))
  show(rest as unknown as PluginContext['rest'])
  fireEvent.click(await screen.findByText('新建对话'))
  await screen.findByRole('alert')
  fireEvent.click(screen.getByText('新建对话'))
  await waitFor(() => expect(host.newChat).toHaveBeenCalledTimes(2))
  const [owner, options] = vi.mocked(host.newChat).mock.calls[0]
  expect(owner).toEqual(route)
  expect(options?.firstMessage?.cwd).toBe('/srv/shop')
  expect(options?.firstMessage?.origin).toEqual({
    label: '门店 / 冷萃', pluginId: 'operations', preparePath: '/topic-chats/prepare?business_id=shop&topic_id=coffee'
  })
  expect(vi.mocked(host.newChat).mock.calls[1][1]).toEqual(options)
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  fireEvent.click(screen.getByText('主题对话'))
  fireEvent.click(await screen.findByText('新建对话'))
  await waitFor(() => expect(host.newChat).toHaveBeenCalledTimes(3))
  expect(vi.mocked(host.newChat).mock.calls[2][1]?.firstMessage?.requestId).not.toBe(options?.firstMessage?.requestId)
})

it('retries a failed read and resumes the latest segment on its owner', async () => {
  const rest = vi.fn().mockRejectedValueOnce(new Error('读取失败')).mockResolvedValueOnce({ items: [chat], archived: false }).mockResolvedValue({ ...chat, archived: false })
  show(rest)
  fireEvent.click(await screen.findByText('刷新列表'))
  fireEvent.click(await screen.findByText('文案修改'))
  await waitFor(() => expect(host.openSession).toHaveBeenCalledWith('tip', { route, profile: 'work' }))
})

it('opens archived history without opening a writable session', async () => {
  const rest = vi.fn().mockResolvedValueOnce({ items: [chat], archived: true })
    .mockResolvedValue({ items: [{ role: 'user', content: '保留的消息' }], more: false })

  show(rest)
  fireEvent.click(await screen.findByText('文案修改'))
  await screen.findByText(/保留的消息/)
  expect(screen.queryByText('新建对话')).toBeNull()
  expect(host.openSession).not.toHaveBeenCalled()
})
