import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AndroidTrial } from './android-trial'

afterEach(cleanup)
const card = { id: 'trial:one', day: '2026-12-21', title: '读书日', platform: 'book.example', revision: 'a'.repeat(64) }

it('hands off only the selected identity and requires explicit reconciliation before another phone transfer', async () => {
  let held = false
  let canClear = false
  const send = vi.fn(async () => {held = true})

  const rest = vi.fn(async (_path: string, data: { body: { action: string } }) => {
    if (data.body.action === 'trial_clear') {
      held = false

      return { state: 'cleared' }
    }

    return { items: [{...card, held, can_clear: canClear}] }
  })

  render(<AndroidTrial account="shop" busy={false} ctx={{ rest } as unknown as PluginContext} epoch={9} send={send} topic="book" />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('交接试运营样稿'))
  fireEvent.click(await screen.findByText('交给这部手机'))
  await screen.findByText(/满两分钟/)
  expect(send).toHaveBeenCalledExactlyOnceWith({ id: card.id, revision: card.revision, trial: true })
  expect(screen.queryByText('交给这部手机')).toBeNull()
  canClear = true
  fireEvent.click(screen.getByText('刷新试运营样稿'))
  fireEvent.click(await screen.findByText('核对未发并解除交接'))
  expect(screen.getByRole('dialog').textContent).toContain(card.title)
  fireEvent.click(screen.getByRole('button', {name: '取消'}))
  expect(rest.mock.calls.map(([, req]) => req.body.action)).not.toContain('trial_clear')
  fireEvent.click(screen.getByText('核对未发并解除交接'))
  fireEvent.click(screen.getByRole('button', {name: '确认未发且已清空'}))
  await screen.findByText('交给这部手机')
  expect(rest.mock.calls.filter(([, req]) => req.body.action === 'trial_clear')).toEqual([
    ['/workspaces/phone-draft', {method:'POST', body: { action:'trial_clear', account:'shop', epoch:9,
      id: card.id, revision: card.revision }}]
  ])
  expect(send).toHaveBeenCalledTimes(1)
})

it.each(['pending', 'applied'])('does not offer to transfer a migrated %s draft', async state => {
  const send = vi.fn()
  const rest = vi.fn(async () => ({ items: [{ ...card, transfer_block: state }] }))
  render(<AndroidTrial account="shop" busy={false} ctx={{rest} as unknown as PluginContext} epoch={1} send={send} topic="book"/>)
  fireEvent.click(screen.getByText('交接试运营样稿'))
  await screen.findByText(state === 'pending' ? /查看迁移记录/ : /迁移记录显示相同样稿已发布/)
  expect(screen.queryByText('交给这部手机')).toBeNull()
  expect(send).not.toHaveBeenCalled()
})

it('requires a fresh check on delivery uncertainty', async () => {
  const send = vi.fn(async () => {throw new Error('unknown')})
  const rest = vi.fn(async () => ({items:[card]}))
  render(<AndroidTrial account="shop" busy={false} ctx={{rest} as unknown as PluginContext} epoch={1} send={send} topic="book" />)
  fireEvent.click(screen.getByText('交接试运营样稿'))
  fireEvent.click(await screen.findByText('交给这部手机'))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('交接结果未确认'))
  expect(screen.queryByText('交给这部手机')).toBeNull()
  expect(send).toHaveBeenCalledTimes(1)
})
