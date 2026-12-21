import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, it, vi } from 'vitest'

import { SearchSchedule, type SearchTiming } from './search-schedule'
import type { Guest } from './types'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const day = '2026-12-22'
const token = 'a'.repeat(32)
const due = Date.parse(day + 'T09:00:00+08:00') / 1000

const timing: SearchTiming = { day, zone: 'Asia/Shanghai', start: '08:00', end: '22:00',
  slots: ['09:00'], review: 'b'.repeat(64) }

function setup() {
  vi.useFakeTimers()
  vi.setSystemTime(due * 1000 - 60000)
  const guest = Object.assign(new EventTarget(), { getURL: () => 'https://books.example/' }) as unknown as Guest
  const run = vi.fn()
  const pause = vi.fn()

  const api = vi.fn(async (action: string, _body: Record<string, unknown>) => action === 'schedule_create' ? {
    revision: 5, ticket: token, timing: { ...timing, booking: { id: 'one', at: '09:00', day, due, state: 'waiting' } }
  } : { revision: 5, timing })

  function Form() {
    const [value, setValue] = useState(timing)

    return <SearchSchedule api={api} busy={false} guest={guest} origin="https://books.example"
      pause={pause} revision={5} rule={{path:'/find',parameter:'q',layout:'article'}}
      run={run} task={work => void work({ guest, site:'site', origin:'https://books.example', assertCurrent: vi.fn() })}
      timing={value} update={setValue} word="手冲" />
  }

  const view = render(<Form />)
  fireEvent.click(screen.getByRole('button', { name: '预约今日搜索' }))
  fireEvent.change(screen.getByLabelText('预约时间'), { target: { value: '09:00' } })
  fireEvent.click(screen.getByRole('button', { name: '核对预约' }))

  return { ...view, guest, run, pause, api }
}

async function approve() {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: '确认预约一次' })) })
}

it('shows the destination and never dispatches early or twice', async () => {
  const { api, run } = setup()
  expect(screen.getByRole('dialog').textContent).toContain('https://books.example/find?q=手冲')
  expect(api).not.toHaveBeenCalled()
  await approve()
  expect(api).toHaveBeenCalledExactlyOnceWith('schedule_create',
    { revision:5, at:'09:00', review:timing.review, keyword:'手冲' })
  await act(() => vi.advanceTimersByTimeAsync(59999))
  expect(run).not.toHaveBeenCalled()
  await act(() => vi.advanceTimersByTimeAsync(90001))
  expect(run).toHaveBeenCalledExactlyOnceWith({ ticket: token, keyword:'手冲' })
  expect(api).toHaveBeenCalledTimes(1)
})

it.each(['navigation', 'cancel', 'unmount', 'blur'])('withdraws the reservation on %s', async reason => {
  const { guest, unmount, run, api } = setup()
  await approve()
  await act(async () => {
    if (reason === 'navigation') { guest.dispatchEvent(new Event('did-start-navigation')) }

    if (reason === 'blur') { globalThis.dispatchEvent(new Event('blur')) }

    if (reason === 'cancel') { fireEvent.click(screen.getByRole('button', { name: '取消预约' })) }

    if (reason === 'unmount') { unmount() }
  })
  await act(() => vi.advanceTimersByTimeAsync(65000))
  expect(run).not.toHaveBeenCalled()
  expect(api).toHaveBeenLastCalledWith('schedule_cancel', {revision:5, id:'one'})
})

it('expires missed timers without dispatch when the laptop wakes after the minute', async () => {
  const { run, api } = setup()
  await approve()
  vi.setSystemTime(due * 1000 + 60000)
  await act(() => vi.advanceTimersByTimeAsync(61000))
  expect(run).not.toHaveBeenCalled()
  expect(api).toHaveBeenLastCalledWith('schedule_cancel', {revision:5, id:'one'})
})
