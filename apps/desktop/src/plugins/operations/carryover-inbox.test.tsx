import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { AttentionPage } from './attention-page'

const scope = { business_id: 'tea', topic_id: 'mountain' }
const day = '2026-11-26'

const manual = {
  id: 'a'.repeat(64),
  day: '2026-11-24',
  cursor: 32,
  platform: 'manual-' + 'a'.repeat(32),
  source: 'reply',
  steps: ['reply'],
  manual: true,
  checking: false
}

const approved = {
  id: 'b'.repeat(64),
  day: '2026-11-25',
  cursor: 3,
  platform: 'zhihu',
  source: 'reply',
  steps: ['like'],
  manual: false,
  checking: true
}

const daily = { scope, day, total: 0, items: [], next: null }
const counts = { total: 2, manual: 1, approved: 1, oldest_day: manual.day }
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))

function view(read: (path: string) => unknown) {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const rest = vi.fn(async (path: string) => read(path))
  render(
    <MemoryRouter
      initialEntries={[
        '/cron?tab=history&historyView=operations.unverified&carryover=' + day + '&business_id=tea&topic_id=mountain'
      ]}
    >
      <AttentionPage ctx={{ rest } as unknown as PluginContext} kind="unverified" />
    </MemoryRouter>
  )

  return { navigate, rest }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('仅通知跨日也能打开原网站回复与独立核对中的通知，不提交步骤', async () => {
  const { navigate, rest } = view(path =>
    path.includes('inbox_before=32')
      ? { ...daily, inbox: { ...counts, items: [approved], next: null } }
      : { ...daily, inbox: { ...counts, items: [manual], next: 32 } }
  )

  await screen.findByText('跨日待核对（2）')
  expect(screen.queryByText(/此前运营日没有/)).toBeNull()
  expect(screen.getByText(/网站回复.*2026-11-24/)).toBeTruthy()
  await click('核对手动回复')
  expect(navigate).toHaveBeenCalledWith(
    '/interactions?tab=messages&platform=' +
      manual.platform +
      '&source=reply&record=' +
      manual.id +
      '&business_id=tea&topic_id=mountain'
  )
  await click('更早通知')
  await screen.findByText(/正在只读核对.*点赞/)
  await click('查看原通知')
  expect(navigate).toHaveBeenLastCalledWith(
    '/interactions?tab=messages&platform=zhihu&source=reply&record=' +
      approved.id +
      '&business_id=tea&topic_id=mountain'
  )
  await click('返回最新通知')
  await screen.findByText(/网站回复.*2026-11-24/)
  expect(rest.mock.calls.map(([url]) => url)).toEqual([
    '/attention/carryover?before=0&day=' + day,
    '/attention/carryover?before=0&day=' + day + '&inbox_before=32',
    '/attention/carryover?before=0&day=' + day
  ])
  expect(screen.queryByText(/重试|重新执行|再次提交/)).toBeNull()
})

it('普通动作与通知分别翻页，不把两步算成两条消息', async () => {
  const { rest } = view(path => ({
    ...daily,
    total: 3,
    items: [
      { cursor: 12, kind: 'publish', state: 'unknown', id: 'post', day: '2026-11-24', created: '2026-11-24T01:30:00Z' }
    ],
    next: path.includes('before=12') ? null : 12,
    inbox: {
      ...counts,
      total: 1,
      manual: 0,
      items: [{ ...approved, steps: ['like', 'reply'], checking: false }],
      next: null
    }
  }))

  await screen.findByText('跨日待核对（4）')
  await screen.findByText(/仍需核对.*点赞.*回复/)
  await click('更早记录')
  await waitFor(() => expect(rest).toHaveBeenLastCalledWith('/attention/carryover?before=12&day=' + day))
  await screen.findByRole('button', { name: '查看原通知' })
})

it.each([{ platform: 'manual-X&topic_id=foreign' }, { source: 'dm' }, { steps: ['submit'] }, { id: '' }])(
  '拒绝范围异常的通知 %o',
  async field => {
    const { navigate } = view(() => ({ ...daily, inbox: { ...counts, items: [{ ...manual, ...field }], next: null } }))
    await screen.findByRole('alert')
    expect(navigate).not.toHaveBeenCalled()
    expect(screen.queryByText('核对手动回复')).toBeNull()
  }
)
