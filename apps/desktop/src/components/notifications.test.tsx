import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest'

import { clearNotifications, notify } from '@/store/notifications'
import { stubResizeObserver } from '@/test/jsdom'

import { NotificationStack } from './notifications'

beforeAll(stubResizeObserver)

describe('toast titles', () => {
  beforeEach(() => {
    clearNotifications()
  })

  afterEach(() => {
    cleanup()
    clearNotifications()
  })

  it.each(['default', 'bottom-right'] as const)(
    'caps the %s toast stack at one back edge and keeps older notifications reachable',
    async placement => {
      for (let index = 0; index < 7; index++) {
        notify({ id: `notice-${index}`, message: `Notice ${index}`, placement, durationMs: 0 })
      }

      render(<NotificationStack />)
      expect(screen.getAllByRole('status')).toHaveLength(1)
      expect(document.querySelectorAll('[data-slot="card-stack-edge"]')).toHaveLength(1)
      fireEvent.click(screen.getByRole('button', { name: /显示.*6 条通知/ }))
      expect(screen.getByText('Notice 0')).toBeTruthy()
      expect(screen.getAllByRole('status')).toHaveLength(7)
      fireEvent.click(screen.getAllByRole('button', { name: /关闭通知/ })[0])
      await waitFor(() => expect(screen.queryByText('Notice 6')).toBeNull())
    }
  )
})

it('displays a supplied speaker only for informational notices, preserving the error icon', () => {
  clearNotifications()
  notify({ kind: 'info', message: '日报', identity: <span>小夏头像</span>, durationMs: 0 })
  render(<NotificationStack />)
  expect(screen.getByText('小夏头像')).toBeTruthy()
  cleanup()
  clearNotifications()
  notify({ kind: 'error', message: '登录失效', identity: <span>小夏头像</span>, durationMs: 0 })
  render(<NotificationStack />)
  expect(screen.queryByText('小夏头像')).toBeNull()
  cleanup()
  clearNotifications()
})
