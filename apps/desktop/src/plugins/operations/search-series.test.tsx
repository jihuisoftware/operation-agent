import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, it, vi } from 'vitest'

import { type ScheduledSearch, SearchSchedule, type SearchTiming } from './search-schedule'
import type { Guest } from './types'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const day = '2026-12-22'
const due = Date.parse(day + 'T09:00:00+08:00') / 1000
const first = 'a'.repeat(32)
const second = 'b'.repeat(32)

const timing: SearchTiming = {
  zone: 'Asia/Shanghai', day, start: '08:00', end: '22:00', slots: ['09:00', '09:15'],
  review: 'c'.repeat(64), series_limit: 12
}

function setup(protectedReceipt = false) {
  vi.useFakeTimers()
  vi.setSystemTime(due * 1000 - 60000)
  const guest = Object.assign(new EventTarget(), { getURL: () => 'https://books.example/' }) as unknown as Guest
  const run = vi.fn<(request: ScheduledSearch) => void>()
  const pause = vi.fn()

  const next = { ...timing, booking: { id: 'second', at: '09:15', day, due: due + 900, state: 'waiting',
    remaining: [], completed: [{at: '09:00', count: 2}] } }

  const api = vi.fn(async (action: string, body: Record<string, unknown>) => action === 'schedule_series'
    ? { revision: 5, ticket: first, request_id: typeof body.request_id === 'string' ? body.request_id : undefined, timing: { ...timing, booking: {
      id: 'first', at: '09:00', day, due, state: 'waiting', remaining: ['09:15'], completed: []
    } } }
    : { revision: 5, timing })

  function Form() {
    const [value, setValue] = useState<SearchTiming>({ ...timing, supports_abandon:protectedReceipt })

    return <SearchSchedule api={api} busy={false} guest={guest} origin="https://books.example"
      pause={pause} revision={5} rule={{path:'/find',parameter:'q',layout:'article'}}
      run={run} task={work => void work({ guest, site:'site', origin:'https://books.example', assertCurrent: vi.fn() })}
      timing={value} update={setValue} word="手冲" />
  }

  render(<Form />)
  fireEvent.click(screen.getByRole('button', { name: '预约今日搜索' }))
  fireEvent.click(screen.getByRole('button', { name: '使用采集时段' }))
  fireEvent.click(screen.getByRole('button', { name: '核对预约' }))
  expect(screen.getByRole('dialog').textContent).toContain('09:00、09:15')

  return { guest, run, api, next }
}

async function dispatchFirst() {
  const fixture = setup()
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: '确认预约 2 次' })) })
  expect(fixture.api).toHaveBeenCalledExactlyOnceWith('schedule_series',
    { revision:5, times: timing.slots, review:timing.review, keyword:'手冲' })
  await act(() => vi.advanceTimersByTimeAsync(60000))
  expect(fixture.run).toHaveBeenCalledTimes(1)
  const request = fixture.run.mock.calls[0][0]
  expect(request.ticket).toBe(first)
  expect(request.accept).toBeTypeOf('function')

  return { ...fixture, accept:request.accept! }
}

it('requires a receipt and a different ticket before the second scheduled time', async () => {
  const { run, next, accept } = await dispatchFirst()
  act(() => accept({ revision:5, ticket:second, timing:next }))
  await act(() => vi.advanceTimersByTimeAsync(899999))
  expect(run).toHaveBeenCalledTimes(1)
  await act(() => vi.advanceTimersByTimeAsync(1))
  expect(run).toHaveBeenCalledTimes(2)
  expect(run.mock.calls[1][0]).toMatchObject({ keyword:'手冲', ticket:second })
})

it('does not guess a new ticket when the result never returns', async () => {
  const { run } = await dispatchFirst()
  await act(() => vi.advanceTimersByTimeAsync(960000))
  expect(run).toHaveBeenCalledTimes(1)
})

it('requires the committed slot even if a response appears terminal', async () => {
  const { run, accept } = await dispatchFirst()
  expect(() => accept({ revision:5, timing })).toThrow('预约')
  await act(() => vi.advanceTimersByTimeAsync(960000))
  expect(run).toHaveBeenCalledTimes(1)
})

it('never acts on a successor for a different reservation even when all times match', async () => {
  const { run, api, next } = setup(true)
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: '确认预约 2 次' })) })
  await act(() => vi.advanceTimersByTimeAsync(60000))
  const accept = run.mock.calls[0][0].accept!
  expect(() => accept({ revision:5, ticket:second, previous_id:'unrelated', timing:next })).toThrow('预约')
  await act(() => vi.advanceTimersByTimeAsync(960000))
  expect(run).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenCalledTimes(1)
})

it('rejects a shifted next time even when the response includes a ticket', async () => {
  const { run, api, next, accept } = await dispatchFirst()
  expect(() => accept({ revision:5, ticket:second, timing:{...next, booking:{ ...next.booking, at:'09:16', due:due + 960 }} }))
    .toThrow('预约')
  await act(() => vi.advanceTimersByTimeAsync(970000))
  expect(run).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenLastCalledWith('schedule_cancel', {id:'second', revision:5})
})

it('leaving after a confirmed result cancels only the remaining slot', async () => {
  const { run, api, guest, next, accept } = await dispatchFirst()
  act(() => accept({ revision:5, ticket:second, timing:next }))
  act(() => guest.dispatchEvent(new Event('did-start-navigation')))
  await act(() => vi.advanceTimersByTimeAsync(960000))
  expect(run).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenLastCalledWith('schedule_cancel', {id:'second', revision:5})
})
