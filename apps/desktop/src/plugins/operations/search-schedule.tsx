import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type LessonPage, locationOf, type SearchRule, validKeyword } from './search-lesson-reader'
import { type SearchMaterial, SearchMaterials } from './search-materials'
import { SearchTimes, SeriesProgress, validTimes } from './search-series'
import type { Guest } from './types'

export interface Booking {
  list_group?: string
  list_expires?: number
  matched?: boolean
  id: string
  day: string
  at: string
  due: number
  state: string
  count?: number
  completed?: { at: string; count: number; added?: number }[]
  remaining?: string[]
  stopped?: 'empty' | 'unchanged' | 'late'
}

export interface SearchTiming {
  day: string
  zone: string
  start: string
  end: string
  slots: string[]
  series_limit?: number
  supports_list?: boolean
  supports_abandon?: boolean
  review: string
  booking?: Booking
}

export interface ScheduledSearch {
  keyword: string
  ticket: string
  accept?: (result: Reply) => void
}

interface Reply {
  request_id?: string
  previous_id?: string
  materials?: SearchMaterial[]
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
  update: (value: SearchTiming, keepResults?: boolean) => void
  run: (request: ScheduledSearch) => void
  pause: () => void
}

interface Review {
  keyword: string
  keep: boolean
  times: string[]
  page: string
  review: string
}

const stale = '预约条件已变化，请重新打开学习搜索。'

function checkTime(item: Booking, timing: SearchTiming, at: string) {
  const stamp = new Date(item.due * 1000)

  const local = new Intl.DateTimeFormat('sv-SE', { timeZone: timing.zone, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

  return Number.isSafeInteger(item.due) && item.day === timing.day && item.at === at &&
    local.format(stamp) === timing.day + ' ' + at && stamp.getSeconds() === 0
}

export function SearchSchedule({ guest, origin, rule, revision, word, busy, timing, api, task, update, run, pause }: Props) {
  const [editing, setEditing] = useState(false)
  const [keep, setKeep] = useState(false)
  const [times, setTimes] = useState([timing.slots[0] ?? ''])
  const [confirm, setConfirm] = useState<Review>()
  const [armed, setArmed] = useState<string>()
  const [unconfirmed, setUnconfirmed] = useState(false)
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
      update(reply.timing, true)
    })
  }

  function arm(choice: Review, reply: Reply, index: number, previousTicket?: string) {
    const booking = reply.timing?.booking
    const ticket = reply.ticket
    const series = choice.times.length > 1

    if (!booking || choice.keep !== Boolean(booking.list_group) || !ticket || ticket === previousTicket || !/^[a-f0-9]{32}$/.test(ticket) ||
      booking.state !== 'waiting' || reply.revision !== revision || !checkTime(booking, timing, choice.times[index]) ||
      !matchesSeries(booking, choice.times, index)) {
      if (index > 0 && !timing.supports_abandon && booking?.state === 'waiting') { abandon(booking.id) }
      throw new Error(stale)
    }

    const url = guest.getURL()
    let invalid = false
    let accepted = false

    const accept = (result: Reply) => {
      if (invalid || accepted) { throw new Error(stale) }
      accepted = true

      const next = result.timing?.booking

      if (next?.state === 'waiting') {
        if (timing.supports_abandon && result.previous_id !== booking.id) { throw new Error(stale) }
        arm(choice, result, index + 1, ticket)
      } else if (!next || next.state !== 'success' || next.id !== booking.id || result.ticket ||
        next.completed?.length !== index + 1 || next.completed[index].at !== booking.at) {
        throw new Error(stale)
      }
    }

    setArmed(booking.id)

    const timer = setTimeout(() => {
      if (invalid) {return}
      stop.current = undefined
      setArmed(undefined)

      if (guest.getURL() !== url || globalThis.document.hidden || Date.now() >= booking.due * 1000 + 60000) {
        abandon(booking.id)
        pause()

        return
      }

      run({ ticket, keyword: choice.keyword, ...(series && { accept }) })
    }, Math.max(0, booking.due * 1000 - Date.now()))

    stop.current = reason => {
      invalid = true
      clearTimeout(timer)
      setArmed(undefined)
      stop.current = undefined

      if (reason !== 'withdraw') {abandon(booking.id)}

      if (reason === 'leave') {pause()}
    }
  }

  function schedule(choice: Review) {
    task(async page => {
      const url = locationOf(page, true).href

      if (url !== choice.page || choice.review !== timing.review) {throw new Error(stale)}
      let invalid = false

      stop.current = () => { invalid = true }
      const reference = timing.supports_abandon ? { request_id: crypto.randomUUID().replaceAll('-', '') } : undefined
      const fields = { revision, review: choice.review, keyword: choice.keyword, ...reference }
      let result: Reply | undefined

      try {
        result = choice.times.length > 1
          ? await api(choice.keep ? 'schedule_reading' : 'schedule_series', { ...fields, times: choice.times })
          : await api('schedule_create', { ...fields, at: choice.times[0] })
        page.assertCurrent()

        if (invalid || !result.timing || guest.getURL() !== url || (reference && result.request_id !== reference.request_id)) {
          throw new Error(stale)
        }

        arm(choice, result, 0)
      } catch (error) {
        stop.current = undefined
        setUnconfirmed(true)

        if (reference) {
          // The lost reply might belong to another booking. Only withdraw our own creation.
          void api('schedule_abandon', { revision, review: choice.review, ...reference }).catch(() => { /* no local timer */ })
        } else if (result?.timing?.booking?.state === 'waiting') {abandon(result.timing.booking.id)}

        throw error
      }

      setEditing(false)
      setKeep(false)
      update(result.timing)
    })
  }

  if (unconfirmed) {
    return <p role="status">预约未确认，本窗口不会执行。请收起后重新打开「学习搜索」核对记录。</p>
  }

  if (item?.state === 'waiting') {
    return <div className="space-y-1">
      <SeriesProgress item={item} />
      <p role="status">已预约 {[item.at, ...(item.remaining ?? [])].join('、')}（{timing.zone}）。
        {armed === item.id ? '请保持原窗口和页面在前台。离开后不会补跑。' :
          busy ? '正在核对预约。' : '本窗口没有执行凭据，不会补跑。请核对原窗口，或取消剩余预约。'}</p>
      <Button disabled={busy} onClick={() => withdraw(item.id)} size="sm" variant="outline">
        {item.completed?.length ? '取消剩余预约' : '取消预约'}
      </Button>
    </div>
  }

  if (!editing) {
    return <>
      <SeriesProgress item={item} />
      {item?.matched && item.state !== 'running' && <SearchMaterials api={api} busy={busy} guest={guest}
        id={item.id} key={item.id} revision={revision} task={task} />}
      <Button disabled={busy || !validKeyword(word)} onClick={() => setEditing(true)} size="sm" variant="outline">预约今日搜索</Button>
    </>
  }

  return <div className="space-y-2">
    <p>{timing.day} · {timing.zone} · 工作时段 {timing.start} 至 {timing.end}，到点前请保持当前页面在前台。</p>
    <SearchTimes busy={busy} change={setTimes} times={times} timing={timing} />
    {timing.supports_list && times.length > 1 && <label className="flex items-start gap-2">
      <input checked={keep} disabled={busy} onChange={event => setKeep(event.target.checked)} type="checkbox" />
      暂存本组未入库的公开链接。原窗口保留到今天结束或收起教学，后台只留核对摘要。打开前仍需逐篇确认。
    </label>}
    <div className="flex flex-wrap items-center gap-2">
      <Button disabled={busy || !validTimes(timing, times) || !validKeyword(word)}
        onClick={() => setConfirm({ keyword: word.trim(), times, keep: Boolean(timing.supports_list && keep && times.length > 1),
          page: guest.getURL(), review: timing.review })} size="sm">核对预约</Button>
      <Button disabled={busy} onClick={() => { setEditing(false); setKeep(false) }} size="sm" variant="ghost">收起预约</Button>
    </div>
    {confirm && <ConfirmDialog confirmLabel={confirm.times.length > 1 ? '确认预约 ' + confirm.times.length + ' 次' : '确认预约一次'}
      description={origin + rule.path + '?' + rule.parameter + '=' + confirm.keyword +
        '。每次只访问一个结果页，网站可能保留关键词。不会打开文章、保存资料或调用模型。失焦、错过时间或未确认结果时停止。' +
        (confirm.times.length > 1 ? '结果为空或没有新增作品编号时也会停止。' : '') +
        (confirm.keep ? '仅在原窗口暂存本组未入库链接。' : '')}
      dismissOnConfirm onClose={() => setConfirm(undefined)} onConfirm={() => schedule(confirm)} open
      title={`确认在今天 ${confirm.times.join('、')}（${timing.zone}）搜索？`} />}
  </div>
}

function matchesSeries(booking: Booking, times: string[], index: number) {
  if (times.length === 1) { return !booking.remaining && !booking.completed }

  return booking.completed?.length === index && booking.completed.every((row, i) => row.at === times[i]) &&
    booking.remaining?.length === times.length - index - 1 &&
    booking.remaining.every((at, i) => at === times[index + 1 + i])
}
