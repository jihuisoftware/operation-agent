import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { DeliveryStatus } from './site-delivery-panel'

afterEach(cleanup)

const unknown = { state: 'unknown', reply: '周六开放。' } as const

it('returns an unclaimed timeout only to the draft', () => {
  const verify = vi.fn()

  render(<DeliveryStatus busy={false} delivery={{ ...unknown, state: 'cancelled', timeout: 'pickup' }} verify={verify} />)
  expect(screen.getByRole('status').textContent).toContain('回复尚未发送')
  expect(screen.getAllByRole('button')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: '退回已复核草稿' }))
  expect(verify).toHaveBeenCalledOnce()
})

it.each([
  ['send', '回复可能已发送'],
  ['check', '原回复仍未确认']
] as const)('only offers another read for a %s timeout', (timeout, message) => {
  const verify = vi.fn()

  render(<DeliveryStatus busy={false} delivery={{ ...unknown, timeout }} verify={verify} />)
  expect(screen.getByRole('status').textContent).toContain(message)
  expect(screen.getAllByRole('button')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: '只读核对本人回复' }))
  expect(verify).toHaveBeenCalledOnce()
})

it('offers only a fresh read after the original account or browser scope changed', () => {
  const verify = vi.fn()

  const view = render(<DeliveryStatus busy={false} delivery={{ ...unknown, check_expired: true }} verify={verify} />)

  expect(screen.getByRole('status').textContent).toContain('结果未采用')
  expect(screen.getAllByRole('button')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: '只读核对本人回复' }))
  expect(verify).toHaveBeenCalledTimes(1)
  view.rerender(<DeliveryStatus busy={false} delivery={{ ...unknown, state: 'checking' }} verify={verify} />)
  expect(screen.queryByRole('button')).toBeNull()
  expect(screen.getByRole('status').textContent).toContain('正在核对原评论')
})

it('keeps the original reply visible without retargeting a read to a changed comment', () => {
  const verify = vi.fn()

  const view = render(<DeliveryStatus busy={false} delivery={{ ...unknown, target_changed: true }} verify={verify} />)

  expect(screen.getByRole('status').textContent).toContain('原平台人工核对')
  expect(screen.getByText(unknown.reply)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
  view.rerender(<DeliveryStatus busy delivery={unknown} verify={verify} />)
  fireEvent.click(screen.getByRole('button', { name: '只读核对本人回复' }))
  expect(verify).not.toHaveBeenCalled()
})
