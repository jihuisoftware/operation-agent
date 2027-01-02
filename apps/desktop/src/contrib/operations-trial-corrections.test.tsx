import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { OperatorPage } from '@/plugins/operations/operator-page'
import { TrialRecord } from '@/plugins/operations/trial-record'

import { discoverBundledPlugins } from './plugins'

vi.mock('./runtime-loader', () => ({ watchRuntimePlugins: vi.fn() }))
beforeAll(async () => { await discoverBundledPlugins() })
afterEach(cleanup)

const version = 'a'.repeat(64)

const sample = { day:'2026-12-17', id:'metric', value:9, name:'咨询', definition:'按人去重', unit:'人', window_hours:24,
  surface:'web', observed_at:'2026-12-16T16:30:00Z', observation_timezone:'Asia/Shanghai' }

const draft = { id:'post', topic_id:'topic', day:'2026-12-14', trial_started:'2026-12-14', revision:2,
  title:'访谈笔记', body:'手写记录', platform:'douyin', publication_account:'author', account:'人工发布',
  publication_url:'https://www.douyin.com/video/123456', publication_day:'2026-12-15', measurements:[sample],
  sampling:{ today:'2026-12-18', timezone:'Asia/Shanghai', version:'b'.repeat(64), corrections:{ metric:version } } }

function open() {
  fireEvent.click(screen.getByText(/访谈笔记/))
  fireEvent.click(screen.getByRole('button', { name:/更正读数/ }))

  return within(screen.getByRole('dialog'))
}

it('previews only a changed value, keeps the original time and sends no mutable sample metadata', () => {
  const change = vi.fn()
  render(<TrialRecord change={change} row={draft} />)
  const dialog = open()
  const submit = dialog.getByRole('button', { name:'确认更正' })
  const input = dialog.getByLabelText('更正后的数值')

  expect(dialog.getByText(/00:30/)).toBeTruthy()
  expect(submit.matches(':disabled')).toBe(true)
  fireEvent.change(input, { target:{ value:'9' } })
  expect(submit.matches(':disabled')).toBe(true)
  fireEvent.change(input, { target:{ value:'0' } })
  expect(dialog.getByText(/9人 → 0人/)).toBeTruthy()
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(submit)
  expect(change).toHaveBeenCalledExactlyOnceWith('correct_sample', {
    metric_id:'metric', report_version:version, confirmed:'yes', value:'0'
  })
})

it('closes a stale confirmation and keeps the correction trail visible without an edit grant', async () => {
  const change = vi.fn()
  const view = render(<TrialRecord change={change} row={draft} />)
  const dialog = open()
  fireEvent.change(dialog.getByLabelText('更正后的数值'), { target:{ value:'7' } })
  const updated = { ...sample, id:'revised', value:5, corrections:[{ before:9, after:5, at:'2026-12-18T09:15:00Z' }] }

  view.rerender(<TrialRecord change={change} row={{ ...draft, sampling:undefined, measurements:[updated] }} />)
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(screen.queryByRole('button', { name:/更正读数/ })).toBeNull()
  fireEvent.click(screen.getByText(/更正记录/))
  expect(screen.getByText(/9人 → 5人/)).toBeTruthy()
  expect(change).not.toHaveBeenCalled()
})

it('keeps an unfinished new reading separate from a correction', () => {
  render(<TrialRecord change={vi.fn()} row={draft} />)
  fireEvent.click(screen.getByText(/访谈笔记/))
  fireEvent.change(screen.getByLabelText('数值'), { target:{ value:'6' } })
  expect(screen.getByRole('button', { name:/更正读数/ }).matches(':disabled')).toBe(true)
  fireEvent.click(screen.getByRole('button', { name:'清空待登记读数' }))
  expect(screen.getByRole('button', { name:/更正读数/ }).matches(':disabled')).toBe(false)
})

it.each(['recorded','unconfirmed'])('checks only the correction receipt after disconnect (%s)', async state => {
  const writes:Record<string,unknown>[] = []

  const rest = vi.fn(async (_path:string, opts?:{ body:Record<string,unknown> }) => {
    if (!opts?.body) {
      return { active:true, epoch:4, tasks:[], reports:[], stops:[], experiences:[], candidates:[], drafts:[draft] }
    }

    writes.push(opts.body)

    if (opts.body.action === 'correct_sample_status') {return { state }}
    throw new Error('offline')
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="platforms" />)
  await screen.findByText(/访谈笔记/)
  const dialog = open()
  fireEvent.change(dialog.getByLabelText('更正后的数值'), { target:{ value:'6' } })
  fireEvent.click(dialog.getByRole('button', { name:'确认更正' }))
  await waitFor(() => expect(writes).toHaveLength(2))
  expect(writes[0]).toMatchObject({ action:'correct_sample', revision:2, metric_id:'metric', value:'6', confirmed:'yes' })
  expect(writes[1]).toEqual({ action:'correct_sample_status', report_version:version,
    report_id:writes[0].report_id, epoch:4, target_topic:'topic' })

  if (state === 'recorded') {expect(screen.queryByRole('alert')).toBeNull()}
  else {expect((await screen.findByRole('alert')).textContent).toContain('不要重复登记')}
})
