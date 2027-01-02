import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { catalog } from './plan-fixtures'
import { PlatformTaskChecks } from './platform-task-checks'
import { ScheduledInboxes } from './scheduled-inboxes'

afterEach(cleanup)

const site = 'manual-tea'
const ready = { site, name: '茶园', origin: 'https://tea.invalid', binding: 'prior', identity: 'tea-owner' }
const issues = { [site]: { name: '茶园', reason: 'unknown' as const } }

it('preserves a temporarily suspended site and still permits revoking it', () => {
  const { policy } = catalog()
  policy.modules.dm = true
  policy.allowed.reply = true
  policy.scheduled_inboxes = { [site]: 'prior' }
  policy.inbox_drafts = [site]
  const change = vi.fn()

  const view = render(<ScheduledInboxes change={change} issues={issues} options={[]} policy={policy} />)
  const checkbox = screen.getByRole('checkbox', { name: /茶园.*定时收件已暂停.*重新检查登录/ })

  expect(checkbox.getAttribute('aria-checked')).toBe('true')
  expect(screen.getByText(/已暂停拟稿/)).toBeTruthy()
  expect(screen.queryByText(/tea-owner/)).toBeNull()
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(checkbox)
  expect(change).toHaveBeenCalledExactlyOnceWith({ ...policy, scheduled_inboxes: {}, inbox_drafts: [] })
  view.rerender(<ScheduledInboxes change={change} options={[ready]} policy={policy} />)
  expect(screen.queryByText(/已暂停拟稿/)).toBeNull()
  expect(screen.getByRole('checkbox', { name: /茶园.*tea-owner/ }).getAttribute('aria-checked')).toBe('true')
})

it.each([['unknown', '登录身份未确认'], ['verification', '安全验证'], ['logged_out', '账号已退出'],
  ['unstable', '稳定的站内账号']] as const)('explains %s without offering a grant or leaking the account', (reason, label) => {
  const { policy } = catalog()
  policy.modules.dm = true
  const change = vi.fn()

  render(<ScheduledInboxes change={change} issues={{ [site]: { name: '茶园', reason } }} options={[]} policy={policy} />)
  const box = screen.getByRole('checkbox', { name: new RegExp('茶园.*暂不能开启.*' + label) })

  expect(box.matches(':disabled')).toBe(true)
  fireEvent.click(box)
  expect(change).not.toHaveBeenCalled()
})

it('separates a saved drafting choice from permission to run on the current account', async () => {
  const rest = vi.fn(async () => ({ enabled: true, worker_online: true, held: false, replies: true,
    platforms: [{ site, name: '茶园', inbox: 'changed', inbox_issue: 'unknown', verified_account: false,
      drafts: true, distribution: false, receipts: [] }] }))

  render(<PlatformTaskChecks ctx={{ rest } as unknown as PluginContext} owner={{ profile: 'local', connectionId: 'local' }}
    scope={{ business_id: 'business', topic_id: 'topic' }} topic="门店" />)
  fireEvent.click(screen.getByRole('button', { name: '核对网页任务' }))
  const row = within(await screen.findByRole('group', { name: '茶园' }))

  expect(row.getByText(/自动拟稿已暂停/)).toBeTruthy()
  expect(row.getByText(/登录身份未确认/)).toBeTruthy()
  expect(row.queryByText(/已选自动拟稿/)).toBeNull()
})
