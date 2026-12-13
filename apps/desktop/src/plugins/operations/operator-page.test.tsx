import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { OperatorPage } from './operator-page'

afterEach(cleanup)
const card = {
  active: true,
  epoch: 7,
  browse: false,
  reports: [],
  stops: [],
  experiences: [],
  candidates: [],
  drafts: [],
  tasks: [
    {
      id: 'r',
      topic_id: 't',
      topic: '咖啡店',
      label: '试运营样稿',
      status: 'review',
      revision: 3,
      reason: '先确认营业时间',
      window: ['09:00', '18:00'],
      instruction: '',
      expected_output: '一份待审稿件'
    }
  ]
}

it('approves only the displayed task revision in the owning topic', async () => {
  const rest = vi.fn().mockResolvedValue(card)
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '批准执行' }))
  await waitFor(() =>
    expect(rest).toHaveBeenCalledWith('/operator/tasks/r', {
      method: 'POST',
      body: expect.objectContaining({ epoch: 7, revision: 3, target_topic: 't', action: 'approve' })
    })
  )
})
it('a stopped business can inspect its plan without authorizing work', async () => {
  const rest = vi.fn().mockResolvedValue({ ...card, active: false })
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  expect((await screen.findByRole('button', { name: '批准执行' })).closest('fieldset')?.disabled).toBe(true)
})
