import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { catalog } from './plan-fixtures'
import { ScheduledInboxes } from './scheduled-inboxes'

afterEach(cleanup)

it('requires separate consent and never silently switches a scheduled read to a new account', () => {
  const { policy } = catalog()
  policy.modules.dm = true
  const change = vi.fn()
  const row = { site: 'douyin', name: '抖音', identity: 'reader', binding: 'one', origin: 'https://www.douyin.com' }
  const { rerender } = render(<ScheduledInboxes change={change} options={[row]} policy={policy} />)
  const toggle = screen.getByRole('checkbox', { name: /抖音.*reader/ })
  expect(toggle.getAttribute('aria-checked')).toBe('false')
  fireEvent.click(toggle)
  const granted = { ...policy, scheduled_inboxes: { douyin: 'one' } }
  expect(change).toHaveBeenCalledWith(granted)
  rerender(
    <ScheduledInboxes change={change} options={[{ ...row, identity: 'other', binding: 'two' }]} policy={granted} />
  )
  expect(screen.queryByText(/other/)).toBeNull()
  fireEvent.click(screen.getByRole('checkbox', { name: /原账号不可用/ }))
  expect(change).toHaveBeenLastCalledWith({ ...policy, scheduled_inboxes: {} })
})

it('only opts the selected platform into drafting and removes consent with intake', () => {
  const { policy } = catalog()
  policy.modules.dm = true
  policy.allowed.reply = true
  policy.scheduled_inboxes = { wechat: 'one', douyin: 'two' }
  policy.inbox_drafts = ['douyin']
  const change = vi.fn()
  const row = { site: 'wechat', name: '公众号', identity: 'writer', binding: 'one', origin: 'https://mp.weixin.qq.com' }
  const { rerender } = render(<ScheduledInboxes change={change} options={[row]} policy={policy} />)
  fireEvent.click(screen.getByRole('checkbox', { name: '公众号自动拟回复草稿' }))
  const both = { ...policy, inbox_drafts: ['douyin', 'wechat'] }
  expect(change).toHaveBeenCalledWith(both)
  rerender(<ScheduledInboxes change={change} options={[row]} policy={both} />)
  fireEvent.click(screen.getByRole('checkbox', { name: /公众号.*writer/ }))
  expect(change).toHaveBeenLastCalledWith({ ...policy, scheduled_inboxes: { douyin: 'two' } })
})
