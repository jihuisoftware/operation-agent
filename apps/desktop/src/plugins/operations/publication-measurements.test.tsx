import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentPreview } from './content-preview'
import { PublicationMeasurements } from './publication-measurements'

afterEach(cleanup)

const root = '/content/publications/post'
const path = root + '/metrics'

const view = {
  key: 'binding', today: '2026-12-22', day: '2026-12-19', earliest_time: '17:40', timezone: 'Asia/Shanghai', has_post_id: true,
  items: [{ day: '2026-12-20', name: '咨询', definition: '按访客去重', value: 9, unit: '次', window_hours: 24,
    observed_at: '2026-12-20T01:15:00Z' }]
}

const body = {
  key: 'binding', day: view.today, time: '11:30', name: '咨询', definition: '按访客去重', window_hours: 24, value: 0, unit: '次'
}

interface Options {
  method?: string
  body?: unknown
}

function fixture(save: (url: string, options: Options) => Promise<unknown>, binding = 'binding') {
  const rest = vi.fn(async (url: string, options?: Options) => {
    if (url === root) {
      return { measurement_key: binding, content: { id: 'draft', publication_action_id: 'post', publication_state: 'published' }, sources: [], assets: [] }
    }

    if (options?.method === 'POST') { return save(url, options) }

    if (url === path) { return view }
    throw new Error('意外调用 ' + url)
  })

  return { rest, ctx: { rest } as unknown as PluginContext, writes: () => rest.mock.calls.filter(([, options]) => options?.method === 'POST') }
}

async function fill() {
  fireEvent.click(await screen.findByRole('button', { name: '登记经营指标' }))
  fireEvent.click(await screen.findByRole('button', { name: '沿用口径' }))
  expect(screen.getByText(/采样 · .*09:15:00 · Asia\/Shanghai/)).toBeTruthy()
  expect(screen.getByLabelText<HTMLInputElement>('实际读数').value).toBe('')
  expect(screen.getByLabelText<HTMLInputElement>('观察日期').value).toBe(view.today)
  const date = screen.getByLabelText<HTMLInputElement>('观察日期')
  const clock = screen.getByLabelText<HTMLInputElement>('采样时刻（选填）')
  expect(date.min).toBe(view.day)
  fireEvent.change(date, { target: { value: view.day } })
  expect(clock.min).toBe(view.earliest_time)
  fireEvent.change(date, { target: { value: view.today } })
  expect(clock.min).toBe('')
  fireEvent.change(screen.getByLabelText('实际读数'), { target: { value: '0' } })
  fireEvent.change(screen.getByLabelText('采样时刻（选填）'), { target: { value: body.time } })
  fireEvent.click(screen.getByRole('button', { name: '保存公开指标' }))
}

it('records a real zero from the original preview without asking for account or post IDs', async () => {
  const { ctx, rest, writes } = fixture(async () => ({ state: 'saved' }))
  render(<ContentPreview ctx={ctx} identity="post" publication refresh={async () => {}} />)
  await screen.findByRole('button', { name: '登记经营指标' })
  expect(rest.mock.calls.map(([url]) => url)).toEqual([root])
  await fill()
  await screen.findByText('已登记公开指标。')
  expect(writes()).toEqual([[path, { method: 'POST', body }]])
  expect(screen.getByLabelText<HTMLInputElement>('实际读数').value).toBe('')
  expect(screen.getByLabelText<HTMLInputElement>('采样时刻（选填）').value).toBe('')
})

it('checks lost responses and only allows verification while the result is unknown', async () => {
  let checks = 0

  const { ctx, writes } = fixture(async url => {
    if (url === path + '/check' && ++checks === 2) { return { state: 'recorded' } }
    throw new Error('临时中断 409 字节')
  })

  render(<PublicationMeasurements binding="binding" ctx={ctx} identity="post" />)
  await fill()
  const retry = await screen.findByRole('button', { name: '仅核对本次登记' })
  expect(screen.queryByRole('button', { name: '保存公开指标' })).toBeNull()
  expect(screen.getByLabelText('实际读数').closest('fieldset')?.disabled).toBe(true)
  fireEvent.click(retry)
  await screen.findByText(/没有重复登记/)
  expect(writes().map(([url]) => url)).toEqual([path, path + '/check', path + '/check'])
  expect(writes().every(([, options]) => JSON.stringify(options?.body) === JSON.stringify(writes()[0][1]?.body))).toBe(true)
})

it('does not treat an explicit conflict as a lost response or overwrite the previous value', async () => {
  const { ctx, writes } = fixture(async () => { throw new Error('Error: 409: {"detail":"同一时刻已有不同读数"}') })
  render(<PublicationMeasurements binding="binding" ctx={ctx} identity="post" />)
  await fill()
  expect((await screen.findByRole('alert')).textContent).toBe('同一时刻已有不同读数')
  expect(writes()).toHaveLength(1)
  expect(screen.getByLabelText<HTMLInputElement>('实际读数').value).toBe('0')
})

it('requires a matching preview and refuses to carry an open form to another account', async () => {
  const { ctx, writes } = fixture(async () => ({}), 'moved')
  const { rerender } = render(<ContentPreview ctx={ctx} identity="post" publication refresh={async () => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: '登记经营指标' }))
  expect((await screen.findByRole('alert')).textContent).toContain('重新打开发布记录')
  expect(screen.queryByLabelText('实际读数')).toBeNull()
  rerender(<ContentPreview ctx={ctx} identity="another" publication refresh={async () => {}} />)
  await waitFor(() => expect(screen.queryByRole('button', { name: '登记经营指标' })).toBeNull())
  expect(writes()).toHaveLength(0)
})

it('keeps the entry visible for review when a later reading is already in use', async () => {
  const { ctx, writes } = fixture(async () => ({ state: 'saved', later_sample: true }))
  render(<PublicationMeasurements binding="binding" ctx={ctx} identity="post" />)
  await fill()
  expect(await screen.findByText(/复盘优先使用较新读数/)).toBeTruthy()
  expect(writes()).toHaveLength(1)
})

it('unlocks the draft only after a missing receipt and does not auto-submit it again', async () => {
  const { ctx, writes } = fixture(async url => {
    if (url.endsWith('/check')) { return { state: 'missing' } }
    throw new Error('连接断开')
  })

  render(<PublicationMeasurements binding="binding" ctx={ctx} identity="post" />)
  await fill()
  expect((await screen.findByRole('alert')).textContent).toContain('未查到本次读数')
  expect(writes().map(([url]) => url)).toEqual([path, path + '/check'])
  expect(screen.getByLabelText<HTMLInputElement>('实际读数').value).toBe('0')
  expect(screen.getByRole('button', { name: '保存公开指标' })).toBeTruthy()
})
