import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AndroidTrial } from './android-trial'
import { TrialRecord } from './trial-record'

afterEach(cleanup)

it.each(['pending', 'applied'] as const)('hides the registration form for a migrated %s copy', state => {
  const change = vi.fn()
  render(<TrialRecord change={change} row={{...draft,transfer_block:state}} />)
  fireEvent.click(screen.getByText(/茶会/))
  expect(screen.getByText(state === 'pending' ? /迁移前已交接/ : /迁移记录显示相同样稿已发布/)).toBeTruthy()
  expect(screen.queryByText('登记已人工发布')).toBeNull()
  expect(screen.queryByLabelText('公开作品链接')).toBeNull()
  expect(change).not.toHaveBeenCalled()
})

const draft = {
  id:'trial:copy', day:'2026-12-21', topic_id:'book', title:'茶会', platform:'books.example',
  body:'原稿', trial_started:'first', account:'人工发布', revision:0
}

const duplicate = { day:'2026-12-14', reference:'a56ab12526f909ef' }
const held = { version:'closed', today:'2026-12-22', reference:duplicate.reference, reconcile_only:true }

function phone(fields:Record<string, unknown>) {
  const send=vi.fn()
  const rest=vi.fn(async () => ({items:[{...draft, revision:'b'.repeat(64), ...fields}]}))

  render(<AndroidTrial account="local" busy={false} ctx={{ rest } as unknown as PluginContext} epoch={1}
    send={send} topic="book" />)
  fireEvent.click(screen.getByText('交接试运营样稿'))

  return { send, rest }
}

it('shows the original handoff day and reference in both places and removes duplicate actions', async () => {
  const { send } = phone({held:false, duplicate_handoff:duplicate})

  render(<TrialRecord change={vi.fn()} row={{...draft,duplicate_handoff:duplicate}} />)
  fireEvent.click(screen.getByText(/茶会/,{ selector:'summary' }))
  await screen.findByText(/bbbbbbbb/)
  const notices = screen.getAllByText(/同文样稿仍有手机交接/)
  expect(notices).toHaveLength(2)

  for (const note of notices) {
    expect(note.textContent).toContain(duplicate.day)
    expect(note.textContent).toContain(duplicate.reference)
  }

  expect(screen.queryByText('交给这部手机')).toBeNull()
  expect(screen.queryByText('登记已人工发布')).toBeNull()
  expect(send).not.toHaveBeenCalled()
})

it('retains manual resolution after stopping without offering a new transfer', async () => {
  const { send, rest } = phone({held:true, can_clear:true, handoff:held})
  await screen.findByText(/仅核对原交接/)

  expect(screen.queryByText('交给这部手机')).toBeNull()
  fireEvent.click(screen.getByText('登记已发布作品'))
  expect(screen.getByLabelText('公开作品链接')).toBeTruthy()
  fireEvent.click(screen.getByText('核对未发并解除交接'))
  const description = screen.getByRole('dialog').textContent
  expect(description).not.toContain('解除后可再次传送')
  expect(description).toContain('不会恢复试运营')
  fireEvent.click(screen.getByRole('button', { name:'取消' }))
  expect(rest).toHaveBeenCalledTimes(1)
  expect(send).not.toHaveBeenCalled()
})

it('keeps ended trials read-only except for verified unresolved handoffs', () => {
  const view = render(<TrialRecord change={vi.fn()} row={{...draft,inactive_trial:true, handoff:held}} />)
  fireEvent.click(screen.getByText(/茶会/))
  expect(screen.getByText(/仅核对原交接/)).toBeTruthy()
  expect(screen.getByText('登记已人工发布')).toBeTruthy()

  view.rerender(<TrialRecord change={vi.fn()} row={{...draft,inactive_trial:true,
    publication_url:'https://books.example/post/tea',after_handoff:true}} />)
  expect(screen.queryByText('登记指标')).toBeNull()

  view.rerender(<TrialRecord change={vi.fn()} row={{...draft,unverified_handoff:true}} />)
  expect(screen.getByText(/无法核实交接时的原稿/)).toBeTruthy()
  expect(screen.queryByText('登记已人工发布')).toBeNull()
})

it('shows a changed manuscript as held without allowing a release or reset', async () => {
  const {send} = phone({held:true, unverified_handoff:true, can_clear:false})
  await screen.findByText(/无法核实交接时的原稿/)
  expect(screen.queryByText('交给这部手机')).toBeNull()
  expect(screen.queryByText('登记已发布作品')).toBeNull()
  expect(screen.queryByText('核对未发并解除交接')).toBeNull()
  expect(send).not.toHaveBeenCalled()
})
