import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { SectionPage } from './section-page'

afterEach(cleanup)

it.each(['review_approved', 'review_verify'])('offers only readback for %s after a phone handover', async state => {
  const row = {
    id: 'handover', kind: 'follow', account: 'me', target: 'fan', state, flow_state: 'verify',
    phone_recheck: true, can_retry: state === 'review_verify', revision: '3::phone-1', reason: '手机接管后请先核对原通知',
    proposal: { actions: ['follow'], reason: '用户已批准', reply: '' }
  }

  const rest = vi.fn(async (path: string, options?: { method?: string }) => {
    if (options?.method === 'POST') { return { ok: true } }

    return path === '/messages/handover' ? row : { total: 1, items: [row], next: null }
  })

  const ctx = { rest, storage: { get: (_key: string, fallback: unknown) => fallback, set: vi.fn() } } as unknown as PluginContext

  render(<MemoryRouter initialEntries={['/interactions?tab=messages&source=follow&record=handover&state=flow_verify']}>
    <SectionPage ctx={ctx} section="interactions" />
  </MemoryRouter>)
  const check = await screen.findByRole('button', { name: '只读核对接管结果' })
  expect(screen.queryByRole('button', { name: /立刻执行|重新执行|一键执行/ })).toBeNull()
  fireEvent.click(check)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/messages/handover',
    expect.objectContaining({ body: expect.objectContaining({ operation: 'verify_review', revision: row.revision }) })))
})
