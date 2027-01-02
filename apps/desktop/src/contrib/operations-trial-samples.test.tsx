import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { OperatorPage } from '@/plugins/operations/operator-page'
import { reportPublication } from '@/plugins/operations/trial-publication'
import { TrialRecord } from '@/plugins/operations/trial-record'

import { discoverBundledPlugins } from './plugins'

vi.mock('./runtime-loader', () => ({ watchRuntimePlugins: vi.fn() }))
beforeAll(async () => { await discoverBundledPlugins() })
afterEach(cleanup)

const local = Intl.DateTimeFormat().resolvedOptions().timeZone
const timezone = local === 'Asia/Shanghai' ? 'America/Lima' : 'Asia/Shanghai'
const day = '2026-12-17'

const draft = { id:'post', topic_id:'topic', day:'2026-12-14', trial_started:'2026-12-14', revision:1,
  title:'采访手记', body:'先征得对方同意。', platform:'douyin', account:'人工发布',
  publication_account:'author', publication_url:'https://www.douyin.com/video/123456',
  publication_day:'2026-12-15', publication_timezone:timezone,
  sampling:{ today:'2026-12-18', timezone, version:'f'.repeat(64) } }

function set(label:string, value:string) {
  fireEvent.change(screen.getByLabelText(label), { target:{ value } })
}

function enter() {
  fireEvent.click(screen.getByText(/采访手记/))
  set('观察日期', day)
  set('观察时长（小时）', '24')
  set('指标名称', '咨询')
  set('统计口径', '按人去重')
  set('单位', '人')
  set('数值', '0')
}

function submit() {
  fireEvent.click(screen.getByRole('button', { name:'登记指标' }))
}

it('sends the topic minute unchanged even when the desktop is elsewhere', () => {
  const change = vi.fn()
  render(<TrialRecord change={change} row={draft} />)
  enter()
  expect(screen.getByLabelText('观察日期').getAttribute('min')).toBe(draft.publication_day)
  expect(screen.getByLabelText('观察日期').getAttribute('max')).toBe(draft.sampling.today)
  set('采样端', 'web')
  set('采样时刻（主题时区）', '00:15')
  submit()
  expect(change).toHaveBeenCalledExactlyOnceWith('sample', {
    name:'咨询', definition:'按人去重', unit:'人', value:'0', window_hours:'24', day,
    report_version:draft.sampling.version, surface:'web', clock_day:day, clock:'00:15', clock_zone:timezone
  })
})

it('accepts a different local calendar day without shifting the business date or retaining a stale clock', () => {
  const change = vi.fn()
  render(<TrialRecord change={change} row={draft} />)
  enter()
  set('采样端', 'web')
  set('采样时刻（主题时区）', '00:15')
  fireEvent.click(screen.getByLabelText(/按本机时区填写/))
  const field = screen.getByLabelText('本机采样日期和时刻')
  expect((field as HTMLInputElement).value).toBe('')
  set('本机采样日期和时刻', '2026-12-16T16:15')
  submit()
  expect(change.mock.calls[0][1]).toMatchObject({ day, clock_day:'2026-12-16', clock:'16:15', clock_zone:local })
  set('采样端', '')
  submit()
  expect(change.mock.calls[1][1]).toMatchObject({ day, surface:'', clock:'', clock_day:'', clock_zone:'' })
})

it('displays an earlier reading in the original observation zone after a timezone change', () => {
  const reading = { day, id:'one', unit:'人', name:'咨询', value:0, definition:'按人去重', window_hours:24,
    surface:'web', observed_at:'2026-12-16T16:15:00Z', observation_timezone:'Asia/Shanghai' }

  const { container } = render(<TrialRecord change={vi.fn()} row={{ ...draft, sampling:{ ...draft.sampling, timezone:'UTC' },
    measurements:[reading] }} />)

  fireEvent.click(screen.getByText(/采访手记/))
  const time = container.querySelector('time[datetime="2026-12-16T16:15:00Z"]')
  expect(time?.textContent).toContain('00:15')
  expect(time?.textContent).toContain('Asia/Shanghai')
})

it('accepts only a matching receipt and never silently falls back to a legacy write', async () => {
  const result = { state:'recorded', revision:2, content_id:draft.id }

  const rest = vi.fn().mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, content_id:'other' })
    .mockResolvedValueOnce({ state:'conflict' }).mockRejectedValueOnce(new Error('400: {"detail":"观察日期错误"}'))

  const send = () => reportPublication({ rest } as unknown as PluginContext, draft.id, 1, 4, 'topic',
    { report_version:draft.sampling.version }, 'sample')

  await send()
  expect(rest).toHaveBeenCalledTimes(1)
  await expect(send()).rejects.toThrow('不要重复登记')
  await expect(send()).rejects.toThrow('观察日期错误')
  expect(rest.mock.calls.map(call => call[1].body.action)).toEqual(['sample','sample','sample_status','sample'])
})

it.each(['recorded','unconfirmed','conflict','offline'])('only queries a lost sample response once (%s)', async state => {
  const calls:Record<string,unknown>[] = []

  const rest = vi.fn(async (_path:string, opts?: { body:Record<string,unknown> }) => {
    if (!opts?.body) {
      return { active:true, epoch:4, tasks:[], reports:[], candidates:[], experiences:[], stops:[], drafts:[draft] }
    }

    calls.push(opts.body)

    if (opts.body.action === 'sample_status' && state !== 'offline') {return { state }}
    throw new Error('offline')
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="platforms" />)
  await screen.findByText(/采访手记/)
  enter()
  submit()
  await waitFor(() => expect(calls.length).toBe(2))
  expect(calls[0]).toMatchObject({ action:'sample', target_topic:'topic', revision:1, epoch:4, value:'0', day })
  expect(calls[0].report_id).toMatch(/^[0-9a-f]{32}$/)
  expect(calls[1]).toEqual({ action:'sample_status', epoch:4, target_topic:'topic',
    report_version:draft.sampling.version, report_id:calls[0].report_id })

  if (state === 'recorded') { expect(screen.queryByRole('alert')).toBeNull() }
  else { expect((await screen.findByRole('alert')).textContent).toContain('不要重复登记') }

  expect(calls.map(item => item.action)).toEqual(['sample','sample_status'])
})
