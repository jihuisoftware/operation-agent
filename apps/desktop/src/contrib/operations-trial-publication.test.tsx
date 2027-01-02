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

const date = '2026-12-16'
const url = 'https://www.douyin.com/video/123456'

const row = { id:'draft', topic_id:'topic', platform:'douyin', title:'采访准备', body:'走访书店前先确认开门时间。',
  account:'人工发布', trial_started:'2026-12-15', day:'2026-12-15', revision:0,
  reporting:{ today:'2026-12-17', timezone:'Asia/Shanghai', version:'f'.repeat(64) } }

function fill() {
  fireEvent.click(screen.getByText(/采访准备/))
  fireEvent.change(screen.getByLabelText('发布账号标识'), { target:{ value:'author' } })
  fireEvent.change(screen.getByLabelText('实际发布日期'), { target:{ value:date } })
  fireEvent.change(screen.getByLabelText('公开作品链接'), { target:{ value:url } })
}

it('requires confirmation again after edits and when a new review replaces the displayed one', () => {
  const change = vi.fn()
  const view = render(<TrialRecord change={change} row={row} />)
  fill()
  const field = screen.getByLabelText('实际发布日期')
  expect(field.getAttribute('min')).toBe(row.day)
  expect(field.getAttribute('max')).toBe(row.reporting.today)
  expect(screen.getByText(/Asia\/Shanghai/)).toBeTruthy()
  const confirm = screen.getByRole('checkbox')
  const submit = screen.getByRole('button', { name:'登记已人工发布' })
  expect(submit.matches(':disabled')).toBe(true)
  fireEvent.click(confirm)
  fireEvent.change(field, { target:{ value:row.day } })
  expect(submit.matches(':disabled')).toBe(true)
  fireEvent.click(confirm)
  expect(submit.matches(':disabled')).toBe(false)
  view.rerender(<TrialRecord change={change} row={{ ...row, reporting:{ ...row.reporting, version:'e'.repeat(64) } }} />)
  expect(screen.getByRole('button', { name:'登记已人工发布' }).matches(':disabled')).toBe(true)
  expect(change).not.toHaveBeenCalled()
})

it.each(['recorded','conflict','unconfirmed','offline'])('only checks the receipt on a lost response with %s status', async state => {
  const writes: Record<string, unknown>[] = []
  let saved = false

  const rest = vi.fn(async (path: string, opts?: { body:Record<string, unknown> }) => {
    if (opts?.body) {
      expect(path).toBe('/operator/trials/draft')
      writes.push(opts.body)

      if (opts.body.action === 'report_status' && state !== 'offline') {
        saved = state === 'recorded'

        return { state }
      }

      throw new Error('connection lost')
    }

    const draft = saved ? { ...row, reporting:undefined, publication_day:date, publication_timezone:row.reporting.timezone,
      publication_url:url, publication_account:'author', revision:1 } : row

    return { active:true, epoch:7, tasks:[], reports:[], stops:[], experiences:[], candidates:[], drafts:[draft] }
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="platforms" />)
  await screen.findByText(/采访准备/)
  fill()
  fireEvent.click(screen.getByRole('checkbox'))
  fireEvent.click(screen.getByRole('button', { name:'登记已人工发布' }))
  await waitFor(() => expect(writes).toHaveLength(2))
  expect(writes[0]).toMatchObject({ action:'report', revision:0, target_topic:'topic', epoch:7, account_id:'author',
    published_day:date, report_version:row.reporting.version, confirmed:'yes', url })
  expect(writes[0].report_id).toMatch(/^[0-9a-f]{32}$/)
  expect(writes[1]).toEqual({ action:'report_status', report_version:row.reporting.version, report_id:writes[0].report_id,
    epoch:7, target_topic:'topic' })

  if (saved) {
    await screen.findByText(/实际发布日期 · 2026-12-16/)
    expect(screen.queryByRole('alert')).toBeNull()
  } else {
    await screen.findByText(/不要重复发布/)
  }

  expect(writes.map(item => item.action)).toEqual(['report','report_status'])
})

it('keeps a historical registration day distinct from a known publication day', () => {
  const old = { ...row, reporting:undefined, publication_day:date, publication_url:url, revision:1 }
  render(<TrialRecord change={vi.fn()} row={old} />)
  fireEvent.click(screen.getByText(/采访准备/))
  expect(screen.getByText('登记日期 · 2026-12-16（未确认实际发布日期）')).toBeTruthy()
  expect(screen.queryByText(/^实际发布日期 ·/)).toBeNull()
})

it('uses the bound author and cannot reuse the confirmation after submission', () => {
  const change = vi.fn()
  render(<TrialRecord change={change} row={{ ...row, account:'author' }} />)
  fireEvent.click(screen.getByText(/采访准备/))
  expect(screen.queryByLabelText('发布账号标识')).toBeNull()
  fireEvent.change(screen.getByLabelText('实际发布日期'), { target:{ value:date } })
  fireEvent.change(screen.getByLabelText('公开作品链接'), { target:{ value:url } })
  fireEvent.click(screen.getByRole('checkbox'))
  const submit = screen.getByRole('button', { name:'登记已人工发布' })
  fireEvent.click(submit)
  expect(change).toHaveBeenCalledExactlyOnceWith('report', { report_version:row.reporting.version,
    published_day:date, account_id:'author', url, confirmed:'yes' })
  expect(submit.matches(':disabled')).toBe(true)
})

it('does not make extra calls on definitive success or rejection', async () => {
  const rest = vi.fn().mockResolvedValueOnce({ content_id:row.id, day:date, publication_timezone:row.reporting.timezone,
    url, account_id:'author', after_handoff:false }).mockRejectedValueOnce(new Error('400: {"detail":"日期无效"}'))

  const ctx = { rest } as unknown as PluginContext
  const fields = { report_version:row.reporting.version, published_day:date, account_id:'author', url, confirmed:'yes' }

  await reportPublication(ctx, row.id, 0, 7, row.topic_id, fields)
  expect(rest).toHaveBeenCalledTimes(1)
  await expect(reportPublication(ctx, row.id, 0, 7, row.topic_id, fields)).rejects.toThrow('日期无效')
  expect(rest).toHaveBeenCalledTimes(2)
  expect(rest.mock.calls[0][1].body.report_id).not.toBe(rest.mock.calls[1][1].body.report_id)
})
