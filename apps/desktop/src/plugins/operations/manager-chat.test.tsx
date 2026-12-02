import { host, type PluginContext } from '@hermes/plugin-sdk'
import type * as SDK from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ManagerChat } from './manager-chat'
import { $workspaces, ownerKey } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async original => ({
  ...(await original<typeof SDK>()),
  host: {
    state: { requestOwner: { get: () => ({ connectionId: 'remote', profile: 'work' }) } },
    profileRoutes: vi.fn(),
    newChat: vi.fn()
  }
}))
afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.clearAllMocks()
})
it('opens the management draft on the selected owner with explicit businesses and tools', async () => {
  const owner = { connectionId: 'remote', profile: 'work' }
  const route = { ...owner, targetProfile: 'work', mode: 'remote' as const }
  vi.mocked(host.profileRoutes).mockResolvedValue([route])
  $workspaces.set({
    [ownerKey(owner)]: {
      catalog: {
        businesses: [
          { id: 'one', name: '甲业务', account: 'a', archived: 0, paused: 0, category: '' },
          { id: 'two', name: '乙业务', account: 'b', archived: 0, paused: 0, category: '' }
        ],
        topics: [],
        accounts: []
      }
    }
  })
  render(<ManagerChat owner={owner} ctx={{ rest: vi.fn() } as unknown as PluginContext} />)
  fireEvent.click(screen.getByText('运营管理对话'))
  fireEvent.click(screen.getByLabelText('乙业务'))
  fireEvent.click(screen.getByText('打开管理对话'))
  await waitFor(() =>
    expect(host.newChat).toHaveBeenCalledWith(
      route,
      expect.objectContaining({
        firstMessage: expect.objectContaining({
          toolsets: ['operations', 'clarify'],
          origin: expect.objectContaining({
            preparePath: '/assistant/prepare?kind=management&business=two'
          })
        })
      })
    )
  )
})
