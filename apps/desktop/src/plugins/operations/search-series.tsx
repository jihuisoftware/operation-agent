import { Button, Input } from '@hermes/plugin-sdk'

import type { Booking, SearchTiming } from './search-schedule'

interface EditorProps {
  timing: SearchTiming
  times: string[]
  busy: boolean
  change: (value: string[]) => void
}

export function validTimes(timing: SearchTiming, times: string[]) {
  return times.length > 0 && times.length <= Math.min(12, timing.series_limit ?? 1) && times.every((at, index) =>
    /^([01]\d|2[0-3]):[0-5]\d$/.test(at) && timing.start <= at && at < timing.end &&
      (index === 0 || times[index - 1] < at))
}

export function SearchTimes({ timing, times, busy, change }: EditorProps) {
  const clock = new Intl.DateTimeFormat('sv-SE', { timeZone: timing.zone, hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23' }).format(new Date())

  const available = [...new Set(timing.slots.filter(at => at > clock && at >= timing.start && at < timing.end))].sort()
  const limit = Math.min(12, timing.series_limit ?? 1)

  return <div className="space-y-2">
    {times.map((at, index) => <div className="flex flex-wrap items-center gap-2" key={index}>
      <Input aria-label={times.length === 1 ? '预约时间' : '预约时间 ' + (index + 1)} disabled={busy}
        onChange={event => change(times.map((old, i) => i === index ? event.target.value : old))} type="time" value={at} />
      {times.length > 1 && <Button aria-label={'移除时间 ' + (index + 1)} disabled={busy}
        onClick={() => change(times.filter((_, i) => i !== index))} size="sm" variant="ghost">移除</Button>}
    </div>)}
    {limit > 1 && <div className="flex flex-wrap gap-2">
      <Button disabled={busy || times.length >= limit} onClick={() => change([...times, ''])}
        size="sm" variant="outline">添加时间</Button>
      {available.length > 1 && <Button disabled={busy} onClick={() => change(available)}
        size="sm" variant="outline">使用采集时段</Button>}
    </div>}
    {times.length > 1 && <p>每次用同一关键词查询一页。没有结果或没有新增作品编号时，停止剩余搜索。</p>}
    {!validTimes(timing, times) && <p role="status">请按先后顺序填写工作时段内的不同时间。</p>}
  </div>
}

const reasons = { empty: '未找到结果', unchanged: '没有新增作品编号', late: '已错过下一时段' }

export function SeriesProgress({ item }: { item?: Booking }) {
  if (!item?.completed?.length) { return null }

  return <section aria-label="分时搜索进度" className="space-y-1">
    {item.completed.map(row => <p key={row.at}>{row.at} · 收到 {row.count} 条结果
      {row.added !== undefined && '，本组新增 ' + row.added + ' 条'}</p>)}
    {item.stopped && <p role="status">{reasons[item.stopped]}，已停止剩余搜索。</p>}
    {item.state === 'cancelled' && <p>已取消剩余搜索。</p>}
  </section>
}
