import { afterEach, expect, it, vi } from 'vitest'
import { $sessionTiles, focusOpenSession } from '@/store/session-states'
import { focusOpenOrigin } from './open-origin'

vi.mock('@/store/session-states', async () => {
  const { atom } = await import('nanostores')
  return { $sessionTiles: atom([]), focusOpenSession: vi.fn(() => 'tile') }
})
afterEach(() => {
  $sessionTiles.set([])
  vi.clearAllMocks()
})

it('reuses the open business draft only on the same gateway and profile', () => {
  const origin = {
    label: '咖啡',
    pluginId: 'operations',
    preparePath: '/assistant/prepare?kind=business&business=cafe'
  }
  const route = { connectionId: 'work', mode: 'remote' as const, profile: 'work', targetProfile: 'shop' }
  $sessionTiles.set([{ storedSessionId: 'draft', ownerRoute: route, chatOrigin: origin }])
  expect(focusOpenOrigin({ ...origin, preparePath: origin.preparePath + '2' }, route)).toBe(false)
  expect(focusOpenOrigin(origin, { ...route, connectionId: 'other' })).toBe(false)
  expect(focusOpenOrigin(origin, { ...route, profile: 'other' })).toBe(false)
  expect(focusOpenOrigin(origin, { ...route, targetProfile: 'another' })).toBe(false)
  expect(focusOpenSession).not.toHaveBeenCalled()
  expect(focusOpenOrigin({ ...origin, label: '改名' }, route)).toBe(true)
  expect(focusOpenSession).toHaveBeenCalledWith('draft')
})
