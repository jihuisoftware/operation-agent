import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { PlatformTaskChecks } from './platform-task-checks'

afterEach(cleanup)

const owner = { profile: 'test', connectionId: 'local' }
const scope = { business_id: 'business', topic_id: 'topic' }

function entry(name: string, rank?: number) {
  return { site: 'manual-' + name, name, verified_account: true, draft_priority: rank,
    distribution: false, drafts: true, inbox: 'selected', receipts: [] }
}

const base = { enabled: true, held: false, worker_online: true, replies: false }

it('shows the next order only for authorized accounts without starting an inbox task', async () => {
  const platforms = [entry('甲站', 2), entry('乙站', 1), { ...entry('丙站', 3), inbox: 'changed' },
    { ...entry('丁站', 4), verified_account: false }, { ...entry('未授权', 5), drafts: false }]

  const rest = vi.fn().mockResolvedValueOnce({ ...base, platforms }).mockResolvedValueOnce({
    ...base, platforms: [entry('甲站', 1), entry('乙站', 2)]
  })

  render(<PlatformTaskChecks ctx={{ rest } as unknown as PluginContext} owner={owner} scope={scope} topic="门店" />)
  fireEvent.click(screen.getByRole('button', { name: '核对网页任务' }))
  expect(await screen.findByText('下轮拟稿顺序 · 乙站 → 甲站')).toBeTruthy()
  expect(screen.getByText(/每轮最多尝试 3 条/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '刷新网页任务' }))
  expect(await screen.findByText('下轮拟稿顺序 · 甲站 → 乙站')).toBeTruthy()
  expect(rest).toHaveBeenCalledTimes(2)

  for (const call of rest.mock.calls) {
    expect(call).toEqual(['/platforms/task-checks?business_id=business&topic_id=topic', { owner }])
  }
})

it.each(['held', 'disabled', 'legacy'])('hides the rotation while paused or without a known order (%s)', async mode => {
  const platforms = mode === 'legacy' ? [entry('甲站'), entry('乙站')] : [entry('甲站', 2), entry('乙站', 1)]

  const rest = vi.fn().mockResolvedValue({ ...base, platforms, enabled: mode !== 'disabled', held: mode === 'held' })

  render(<PlatformTaskChecks ctx={{ rest } as unknown as PluginContext} owner={owner} scope={scope} topic="门店" />)
  fireEvent.click(screen.getByRole('button', { name: '核对网页任务' }))
  await waitFor(() => expect(screen.getByRole('group', { name: '甲站' })).toBeTruthy())
  expect(screen.queryByText(/下轮拟稿顺序/)).toBeNull()
})
