import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { SiteDistribution } from './site-distribution'

afterEach(cleanup)

function view() {
  const state = {
    review: 'one',
    title: '春茶',
    body: '先温杯。',
    limit: 2,
    sources: [],
    files: [],
    releases: [] as unknown[],
    inspections: [] as unknown[],
    options: [
      { site: 'weibo', name: '微博', origin: 'https://weibo.com', account_id: 'tea', binding: 'one-account' },
      { site: 'douyin', name: '抖音', origin: 'https://www.douyin.com', account_id: 'leaf', binding: 'another' }
    ]
  }

  const writes: unknown[] = []

  const rest = vi.fn(async (path: string, params?: { body?: unknown }) => {
    expect(path).toBe('/content/note/distribution')

    if (params?.body) {
      writes.push(params.body)
    }

    return structuredClone(state)
  })

  const ctx = { rest } as unknown as PluginContext
  render(<SiteDistribution ctx={ctx} identity="note" />)
  fireEvent.click(screen.getByRole('button', { name: '跨平台分发' }))

  return { state, writes }
}

it('目标、时间或账号变化均须重新核对，只有勾选的账号进入请求', async () => {
  const { state, writes } = view()
  const send = await screen.findByRole('button', { name: '批准并立即分发' })
  const confirm = screen.getByRole('checkbox', { name: /已核对目标账号/ })
  expect(confirm).toHaveProperty('disabled', true)
  fireEvent.click(screen.getByRole('checkbox', { name: /微博.*tea/ }))
  fireEvent.click(confirm)
  expect(send).toHaveProperty('disabled', false)
  fireEvent.click(screen.getByRole('checkbox', { name: /抖音.*leaf/ }))
  expect(send).toHaveProperty('disabled', true)
  fireEvent.click(confirm)
  state.options[0].account_id = 'new-actor'
  state.options[0].binding = 'changed'
  fireEvent.click(screen.getByRole('button', { name: '刷新记录' }))
  await screen.findByText(/new-actor/)
  expect(screen.getByRole('button', { name: '批准并立即分发' })).toHaveProperty('disabled', true)
  expect(writes).toEqual([])
  fireEvent.click(screen.getByRole('checkbox', { name: /微博.*new-actor/ }))
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对目标账号/ }))
  fireEvent.change(screen.getByLabelText(/发布时间/), { target: { value: '2099-01-02T10:00' } })
  const schedule = screen.getByRole('button', { name: '批准并排期' })
  expect(schedule).toHaveProperty('disabled', true)
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对目标账号/ }))
  fireEvent.click(schedule)
  await waitFor(() =>
    expect(writes).toEqual([
      {
        action: 'approve',
        targets: { weibo: 'changed' },
        confirmed: true,
        review: 'one',
        at: new Date('2099-01-02T10:00').toISOString()
      }
    ])
  )
})

it('结果不明时可单独核对原记录，不带发送许可或其他账号', async () => {
  const { state, writes } = view()
  state.releases = [
    { id: 'release', revision: 3, state: 'unknown', name: '微博', account_id: 'tea', at: '2026-12-30T00:00:00Z' }
  ]
  await screen.findByText('先温杯。')
  fireEvent.click(screen.getByRole('button', { name: '刷新记录' }))
  fireEvent.click(await screen.findByRole('button', { name: '只读核对作品' }))
  await waitFor(() => expect(writes).toEqual([{ action: 'check', release: 'release', revision: 3 }]))
})

it('发布前只读检查不传正文或素材，检查通过后仍需单独批准', async () => {
  const { state, writes } = view()
  fireEvent.click(await screen.findByRole('checkbox', { name: /微博.*tea/ }))
  state.inspections = [
    { site: 'weibo', state: 'ready', video: false, requested: Date.now() / 1000, detail: '页面已识别' }
  ]
  fireEvent.click(screen.getByRole('button', { name: '只读检查所选发布页' }))
  await screen.findByText(/页面已识别/)
  expect(writes).toEqual([{ action: 'inspect', review: 'one', targets: { weibo: 'one-account' }, video_mode: false }])
  expect(screen.getByRole('button', { name: '批准并立即分发' })).toHaveProperty('disabled', true)
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对目标账号/ }))
  fireEvent.click(screen.getByRole('checkbox', { name: /提交结果不明时/ }))
  expect(screen.getByRole('button', { name: '批准并立即分发' })).toHaveProperty('disabled', true)
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对目标账号/ }))
  fireEvent.click(screen.getByRole('button', { name: '批准并立即分发' }))
  await waitFor(() =>
    expect(writes[1]).toEqual({
      action: 'approve',
      review: 'one',
      targets: { weibo: 'one-account' },
      auto_check: true,
      confirmed: true
    })
  )
})
