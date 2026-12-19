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

it('keeps uncertain tasks visible and separate from closed tasks without retrying them', async () => {
  const rest = vi.fn().mockResolvedValue({ ...card, tasks: [
    { ...card.tasks[0], status: 'needs_attention', detail: '先到平台核对' },
    { ...card.tasks[0], id: 'done', status: 'completed' }
  ] })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  await screen.findByText('需要核对 · 1')
  expect(screen.getByText('先到平台核对').closest('details')).toBeNull()
  expect(screen.getByText('其他执行记录 · 1')).toBeTruthy()
  expect(screen.getByText('核对该主题的执行记录')).toBeTruthy()
  expect(rest).toHaveBeenCalledOnce()
})

it('defaults feedback to this topic and never grants a reply permission from a plain observation', async () => {
  const rest = vi.fn().mockResolvedValue(card)
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="experience" topicFeedback />)
  const field = await screen.findByLabelText(/经验或已核实的答复/)
  fireEvent.change(field, { target: { value: '读者更关心冲泡时间' } })
  fireEvent.click(screen.getByText('保存业务经验'))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/operator/experiences', {
    method: 'POST', body: expect.objectContaining({
      category: '受众反馈', statement: '读者更关心冲泡时间', question: '', topic_only: true, epoch: 7
    })
  }))
})
