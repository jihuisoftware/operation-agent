import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentLibrary } from './content-library'
import { PublicationConflict, reviewError, type VerificationHold } from './publication-conflict'

const row = { id: 'new', title: '一篇文章', asset_ids: ['a', 'b'], policy_version: 1, content_revision: 'new-version',
  created: '2026-12-18T06:41:06Z' }

const hold: VerificationHold = {
  state: 'awaiting_verification', revision: 1, detail: '请核对原发布结果。',
  conflict: { id: 'old', created: '2026-12-03T06:27:35Z', state: 'unknown', images_changed: true,
    image_count: 3, business_id: 'biz', topic_id: 'topic' }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('keeps an actionable explanation after approval removes the card, and requests only a read', async () => {
  let approved = false
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/library/')) {
      return { compact: true, content: approved ? [] : [row], actions: [] }
    }

    if (path.endsWith('/approve')) {
      approved = true

      return hold
    }

    return { command_id: 'verify' }
  })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="drafts" />)
  fireEvent.click(await screen.findByRole('button', { name: '审核通过' }))
  expect(await screen.findByText(/一篇文章》已审核，暂未排期/)).toBeTruthy()
  expect(screen.getByText(/原稿 3 张，本稿 2 张/)).toBeTruthy()
  fireEvent.click(screen.getByText('立即核对（不重发）'))
  await screen.findByText(/已请求只读核对/)
  expect(rest).toHaveBeenCalledWith('/actions/old/check', { method: 'POST' })
  expect(rest.mock.calls.every(([path]) => !path.includes('retry') && !path.includes('publish-now'))).toBe(true)
  fireEvent.click(screen.getByText('查看原发布记录'))
  expect(navigate).toHaveBeenCalledWith('/content?tab=published&record=old&business_id=biz&topic_id=topic')
})

it('offers explicit scheduling only after another check, never immediate publication', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/library/')
    ? { compact: true, content: [{ ...row, release: hold }] } : hold)

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="pending" />)
  const retry = await screen.findByRole('button', { name: '重新检查并排期' })

  expect(screen.queryByText('立即发布')).toBeNull()
  fireEvent.click(retry)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/new/approve', {
    method: 'POST', body: { expected_revision: 1, content_revision: 'new-version', version: 1 }
  }))
  await screen.findByText('仍有同文发布记录，未安排发布。')
})

it('never checks another topic through the current topic and strips transport messages', () => {
  const other = { ...hold, conflict: { ...hold.conflict, other_topic: true } }

  render(<PublicationConflict ctx={{} as PluginContext} hold={other} images={2} title="一篇文章" />)
  expect(screen.queryByText('立即核对（不重发）')).toBeNull()
  expect(reviewError(new Error('Error invoking remote method: 400: {"detail":"请重新登录"}'))).toBe('请重新登录')
})

it('keeps the original publication visible without offering to publish a confirmed duplicate', async () => {
  const release = { ...hold, detail: '已在平台发布。', conflict: { ...hold.conflict, state: 'published' } }
  const rest = vi.fn(async () => ({ compact: true, content: [{ ...row, release }] }))

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="pending" />)
  await screen.findByText('已审核 · 同文已发布')
  expect(screen.getByText('查看原发布记录')).toBeTruthy()
  expect(screen.queryByText('立即发布')).toBeNull()
  expect(screen.queryByText('重新检查并排期')).toBeNull()
  expect(screen.queryByText('立即核对（不重发）')).toBeNull()
})
