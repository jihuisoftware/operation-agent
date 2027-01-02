import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { useApprovalReceipt } from './site-approval-receipt'
import { SiteDistribution } from './site-distribution'

afterEach(cleanup)

const path = '/content/note/distribution'

const targets = { weibo: 'first', douyin: 'second' }

const options = [
  { site: 'weibo', name: '微博', origin: 'https://weibo.com', account_id: 'tea', binding: targets.weibo },
  { site: 'douyin', name: '抖音', origin: 'https://www.douyin.com', account_id: 'leaf', binding: targets.douyin }
]

const release = { revision: 1, at: '2027-01-01T10:00:00Z', title: '春茶', detail: '请核对' }

const records = [
  { ...options[0], ...release, id: 'a', state: 'unknown' },
  { ...options[1], ...release, id: 'b', state: 'queued' },
  { ...options[0], ...release, id: 'earlier', state: 'cancelled' }
]

const recorded = { state: 'recorded', releases: ['a', 'b'] }

async function disconnect(first: unknown = recorded) {
  const writes: Record<string, unknown>[] = []
  const probes: Record<string, unknown>[] = []

  const rest = vi.fn(async (url: string, opts?: { body?: Record<string, unknown> }) => {
    if (url === path + '/approval-status' && opts?.body) {
      probes.push(opts.body)

      return probes.length === 1 ? first : recorded
    }

    expect(url).toBe(path)

    if (opts?.body) {
      writes.push(opts.body)
      throw Error('连接中断')
    }

    return { approval_protocol: 1, review: 'article', title: '春茶', body: '先温杯。', limit: 2,
      options, inspections: [], sources: [], files: [], releases: probes.length ? records : [] }
  })

  render(<SiteDistribution ctx={{ rest } as unknown as PluginContext} identity="note" />)
  fireEvent.click(screen.getByRole('button', { name: '跨平台分发' }))
  fireEvent.click(await screen.findByRole('checkbox', { name: /微博.*tea/ }))
  fireEvent.click(screen.getByRole('checkbox', { name: /抖音.*leaf/ }))
  fireEvent.click(screen.getByRole('checkbox', { name: /提交结果不明时/ }))
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对目标账号/ }))
  fireEvent.click(screen.getByRole('button', { name: '批准并立即分发' }))

  return { writes, probes }
}

it('checks one lost approval locally and distinguishes both matching releases from an earlier one', async () => {
  const { writes, probes } = await disconnect()

  await screen.findByText(/已找回本次批准的 2 条本机记录/)
  expect(writes).toHaveLength(1)
  expect(writes[0].approval_id).toMatch(/^[a-f0-9]{32}$/)
  expect(probes).toEqual([{ approval_id: writes[0].approval_id, review: 'article', targets,
    at: '', track: false, auto_check: true, video_sha256: '' }])
  expect(screen.getAllByText('本次批准')).toHaveLength(2)
  expect(screen.getByText('待核对')).toBeTruthy()
  expect(screen.queryByText('已核实发布')).toBeNull()
  expect(screen.getByRole('button', { name: '批准并立即分发' })).toHaveProperty('disabled', true)
})

it.each([{ state: 'unconfirmed' }, { state: 'conflict' }, { state: 'recorded', releases: ['a', 'earlier'] }])(
  'never authorizes again while recovering an unmatched response %j', async result => {
    const { writes, probes } = await disconnect(result)

    await screen.findByRole('alert')
    expect(screen.queryByText('本次批准')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '刷新记录' }))
    await screen.findByText(/尚未找回本次批准/)
    expect(screen.getByRole('checkbox', { name: /已核对目标账号/ }).matches(':disabled')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: '只核对本次批准' }))
    await screen.findByText(/已找回本次批准的 2 条/)
    expect(probes).toEqual([probes[0], probes[0]])
    expect(writes).toHaveLength(1)
  }
)

it('does not retransmit media, the file name or publication authorization when a video approval times out', async () => {
  const rest = vi.fn().mockRejectedValueOnce(new Error('断线')).mockResolvedValueOnce(recorded)
    .mockResolvedValueOnce({ releases: records })

  const ctx = { rest } as unknown as PluginContext
  const { result } = renderHook(() => useApprovalReceipt(ctx, path))

  await act(async () => {
    await result.current.send({ action: 'approve', targets, review: 'draft', confirmed: true, at: 'later',
      track: true, video: { name: '茶.mp4', data: 'uploaded-video-data', authorized: true, sha256: 'hash' } }, 1)
  })
  await waitFor(() => expect(result.current.matched).toEqual(['a', 'b']))
  expect(rest.mock.calls[1][1].body).toEqual({ approval_id: rest.mock.calls[0][1].body.approval_id, targets,
    review: 'draft', at: 'later', track: true, auto_check: false, video_sha256: 'hash' })
  expect(rest).toHaveBeenCalledTimes(3)
})
