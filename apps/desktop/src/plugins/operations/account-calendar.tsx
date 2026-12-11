import { Button, Input, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

interface QueuedDraft {
  content_id: string
  title: string
  topic_id?: string
  business_id?: string
  publish_at: string | null
  detail: string
}
interface Calendar {
  account: string
  mode?: 'fixed' | 'delay'
  timezone: string
  slots: string[]
  delay_minutes?: number
  limit: number
  queue?: QueuedDraft[]
  revision: number
}
type DelayUnit = 'minute' | 'hour' | 'day'
const path = '/account/publication-calendar'

export function AccountCalendar({ ctx }: { ctx: PluginContext }) {
  const [calendar, setCalendar] = useState<Calendar | null>(null)
  const [times, setTimes] = useState('')
  const [delayUnit, setDelayUnit] = useState<DelayUnit>('hour')
  const [delayValue, setDelayValue] = useState(1)
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  const selectClass = 'h-10 w-full rounded border bg-background px-3'
  const normalize = (value: Calendar): Calendar => ({
    ...value,
    mode: value.mode || 'fixed',
    delay_minutes: value.delay_minutes || 60
  })
  const showDelay = (minutes: number) => {
    if (minutes % 1440 === 0) {
      setDelayUnit('day')
      setDelayValue(minutes / 1440)
    } else if (minutes % 60 === 0) {
      setDelayUnit('hour')
      setDelayValue(minutes / 60)
    } else {
      setDelayUnit('minute')
      setDelayValue(minutes)
    }
  }
  useEffect(() => {
    let current = true
    setCalendar(null)
    setNotice('')
    void ctx
      .rest<Calendar>(path)
      .then(value => {
        if (current) {
          const next = normalize(value)
          setCalendar(next)
          setTimes(next.slots.join('、'))
          showDelay(next.delay_minutes!)
        }
      })
      .catch(error => {
        if (current) setNotice(String(error))
      })
    return () => {
      current = false
    }
  }, [ctx])
  async function save() {
    if (!calendar) return
    setPending(true)
    try {
      const delayMinutes = Math.round(delayValue * { minute: 1, hour: 60, day: 1440 }[delayUnit])
      const next = await ctx.rest<Calendar>(path, {
        method: 'PUT',
        body: {
          account: calendar.account,
          revision: calendar.revision,
          mode: calendar.mode || 'fixed',
          timezone: calendar.timezone,
          limit: calendar.limit,
          slots: times.split(/[、，,\s]+/).filter(Boolean),
          delay_minutes: delayMinutes
        }
      })
      const normalized = normalize(next)
      setCalendar({ ...normalized, queue: calendar.queue })
      setTimes(next.slots.join('、'))
      showDelay(normalized.delay_minutes!)
      setNotice('账号发布排期已保存')
    } catch (error) {
      setNotice(String(error))
    } finally {
      setPending(false)
    }
  }
  return (
    <section className="mb-6 space-y-4">
      <div className="space-y-1">
        <h2 className="font-semibold">账号发布排期</h2>
        <p className="text-xs text-muted-foreground">设置审核通过后的默认发布时间，同一账号下的主题共享此排期。</p>
      </div>
      {calendar && (
        <fieldset disabled={pending} className="space-y-4">
          <div className="grid max-w-3xl items-end gap-x-4 gap-y-4 sm:grid-cols-2">
            <label className="grid min-w-0 gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">排期方式</span>
              <select
                className={selectClass}
                value={calendar.mode || 'fixed'}
                onChange={event =>
                  setCalendar({
                    ...calendar,
                    mode: event.target.value as Calendar['mode']
                  })
                }
              >
                <option value="fixed">固定发布时间</option>
                <option value="delay">审核通过后延迟发布</option>
              </select>
            </label>
            <label className="grid min-w-0 gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">发布时区</span>
              <Input className="h-10" value={calendar.timezone} onChange={e => setCalendar({ ...calendar, timezone: e.target.value })} />
            </label>
            {(calendar.mode || 'fixed') === 'fixed' ? (
              <label className="grid min-w-0 gap-1.5">
                <span className="text-xs font-medium text-muted-foreground">每日发布时段</span>
                <Input className="h-10" placeholder="10:00、18:00" value={times} onChange={e => setTimes(e.target.value)} />
              </label>
            ) : (
              <label className="grid min-w-0 gap-1.5">
                <span className="text-xs font-medium text-muted-foreground">审核通过后延迟</span>
                <span className="grid h-10 grid-cols-[minmax(90px,1fr)_96px] overflow-hidden rounded border bg-background">
                  <Input
                    className="h-full rounded-none border-0"
                    min={1}
                    type="number"
                    value={delayValue}
                    onChange={event => setDelayValue(Number(event.target.value))}
                  />
                  <select className="h-full w-full border-0 border-l bg-background px-3" value={delayUnit} onChange={event => setDelayUnit(event.target.value as DelayUnit)}>
                    <option value="minute">分钟</option>
                    <option value="hour">小时</option>
                    <option value="day">天</option>
                  </select>
                </span>
              </label>
            )}
            <label className="grid min-w-0 gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">每日发布上限</span>
              <Input
                className="h-10"
                min={0}
                max={1000}
                type="number"
                value={calendar.limit}
                onChange={e => setCalendar({ ...calendar, limit: Number(e.target.value) })}
              />
            </label>
          </div>
          <div className="flex items-center justify-start">
            <Button disabled={pending} onClick={() => void save()}>
              {pending ? '保存中…' : '保存账号排期'}
            </Button>
          </div>
        </fieldset>
      )}
      {calendar && (
        <p className="text-sm text-muted-foreground">
          {(calendar.mode || 'fixed') === 'fixed'
            ? '审核通过后进入下一个可用固定时段。'
            : '从审核通过时间计算延迟；若额度或账号已占用，会等待下一个可用时间。'}
          同一账号的所有主题共用此上限，每个主题还受运营计划中的图文发布上限约束。
        </p>
      )}
      {calendar?.queue?.map(draft => (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t pt-2 text-sm" key={draft.content_id}>
          <Button
            variant="link"
            onClick={() => {
              const params = new URLSearchParams({ tab: 'pending', record: draft.content_id })
              if (draft.business_id && draft.topic_id) {
                params.set('business_id', draft.business_id)
                params.set('topic_id', draft.topic_id)
              }
              host.navigate('/content?' + params)
            }}
          >
            {draft.title || '查看稿件'}
          </Button>
          <span className="text-muted-foreground">
            {draft.publish_at ? formatTimestamp(draft.publish_at) : draft.detail || '等待排期'}
          </span>
        </div>
      ))}
      {notice && <p role="status">{notice}</p>}
    </section>
  )
}
