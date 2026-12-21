import { Button, ConfirmDialog, Input } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type LessonPage, locationOf, type SearchRule, validKeyword } from './search-lesson-reader'
import type { Guest } from './types'

interface Booking {
  id: string
  day: string
  at: string
  due: number
  state: string
  count?: number
}

export interface SearchTiming {
  day: string
  zone: string
  start: string
  end: string
  slots: string[]
  review: string
  booking?: Booking
}

export interface ScheduledSearch {
  keyword: string
  ticket: string
}

interface Reply {
  revision: number
  timing?: SearchTiming
  ticket?: string
}

interface Props {
  guest: Guest
  origin: string
  rule: SearchRule
  revision: number
  word: string
  busy: boolean
  timing: SearchTiming
  api: (action: string, fields: Record<string, unknown>) => Promise<Reply>
  task: (work: (page: LessonPage) => Promise<void>) => void
  update: (value: SearchTiming) => void
  run: (request: ScheduledSearch) => void
  pause: () => void
}

interface Review {
  keyword: string
  at: string
  page: string
  review: string
}

const stale = '预约条件已变化，请重新打开学习搜索。'

function validTime(timing: SearchTiming, at: string) {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(at) && timing.start <= at && at < timing.end
}

function checkTime(item: Booking, timing: SearchTiming, at: string) {
  const stamp = new Date(item.due * 1000)

  const local = new Intl.DateTimeFormat('sv-SE', { timeZone: timing.zone, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

  return Number.isSafeInteger(item.due) && item.day === timing.day && item.at === at &&
    local.format(stamp) === timing.day + ' ' + at && stamp.getSeconds() === 0
}

export function SearchSchedule({ guest, origin, rule, revision, word, busy, timing, api, task, update, run, pause }: Props) {
  const [editing, setEditing] = useState(false)
  const [at, setAt] = useState(timing.slots[0] ?? '')
  const [confirm, setConfirm] = useState<Review>()
  const stop = useRef<((reason: 'leave' | 'withdraw' | 'unmount') => void) | undefined>(undefined)
  const item = timing.booking

  useEffect(() => {
    const leave = () => {
      setConfirm(undefined)
      stop.current?.('leave')
    }

    const events = ['did-start-navigation', 'did-navigate-in-page']

    for (const event of events) {guest.addEventListener(event, leave)}
    globalThis.addEventListener('blur', leave)

    return () => {
      for (const event of events) {guest.removeEventListener(event, leave)}
      globalThis.removeEventListener('blur', leave)
      stop.current?.('unmount')
    }
  }, [guest])

  function abandon(id: string) {
    void api('schedule_cancel', { revision, id }).catch(() => { /* No other window holds the dispatch ticket. */ })
  }

  function withdraw(id: string) {
    stop.current?.('withdraw')

    task(async page => {
      const reply = await api('schedule_cancel', {revision, id})
      page.assertCurrent()

      if (!reply.timing || reply.revision !== revision) {throw new Error(stale)}
      update(reply.timing)
    })
  }

  function schedule(choice: Review) {
    task(async page => {
      const url = locationOf(page, true).href

      if (url !== choice.page || choice.review !== timing.review) {throw new Error(stale)}
      let invalid = false

      stop.current = () => { invalid = true }

      const result = await api('schedule_create', {revision, at: choice.at, review: choice.review, keyword: choice.keyword})
      const booking = result.timing?.booking
      const ticket = result.ticket

      try {
        page.assertCurrent()

        if (invalid || !booking || !result.timing || booking.state !== 'waiting' ||
          result.revision !== revision || !ticket || !/^[a-f0-9]{32}$/.test(ticket) ||
          !checkTime(booking, timing, choice.at) || guest.getURL() !== url) {
          throw new Error(stale)
        }

        const timer = setTimeout(() => {
          if (invalid) {return}
          stop.current = undefined

          if (guest.getURL() !== url || globalThis.document.hidden || Date.now() >= booking.due * 1000 + 60000) {
            abandon(booking.id)
            pause()

            return
          }

          run({ ticket, keyword: choice.keyword })
        }, Math.max(0, booking.due * 1000 - Date.now()))

        stop.current = reason => {
          invalid = true
          clearTimeout(timer)
          stop.current = undefined

          if (reason !== 'withdraw') {abandon(booking.id)}

          if (reason === 'leave') {pause()}
        }

        setEditing(false)
        update(result.timing)
      } catch (error) {
        if (booking) {abandon(booking.id)}
        throw error
      }
    })
  }

  if (item?.state === 'waiting') {
    return <div className="space-y-1">
      <p role="status">已预约 {item.at}（{timing.zone}）搜索一次。请保持原窗口和页面在前台。离开后不会补跑。</p>
      <Button disabled={busy} onClick={() => withdraw(item.id)} size="sm" variant="outline">取消预约</Button>
    </div>
  }

  if (!editing) {
    return <Button disabled={busy || !validKeyword(word)} onClick={() => setEditing(true)} size="sm" variant="outline">预约今日搜索</Button>
  }

  return <div className="space-y-2">
    <p>{timing.day} · {timing.zone} · 工作时段 {timing.start} 至 {timing.end}，到点前请保持当前页面在前台。</p>
    <div className="flex flex-wrap items-center gap-2">
      <Input aria-label="预约时间" disabled={busy} onChange={event => setAt(event.target.value)} type="time" value={at} />
      <Button disabled={busy || !validTime(timing, at) || !validKeyword(word)}
        onClick={() => setConfirm({ keyword: word.trim(), at, page: guest.getURL(), review: timing.review })} size="sm">核对预约</Button>
      <Button disabled={busy} onClick={() => setEditing(false)} size="sm" variant="ghost">收起预约</Button>
    </div>
    {confirm && <ConfirmDialog confirmLabel="确认预约一次"
      description={origin + rule.path + '?' + rule.parameter + '=' + confirm.keyword +
        '。到时只访问一个结果页，网站可能保留关键词。不会打开文章、保存资料或调用模型。切换页面、窗口失焦或错过时间后不会补跑。'}
      dismissOnConfirm onClose={() => setConfirm(undefined)} onConfirm={() => schedule(confirm)} open
      title={`确认在今天 ${confirm.at}（${timing.zone}）搜索一次？`} />}
  </div>
}
