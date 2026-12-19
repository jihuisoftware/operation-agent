import { Button, formatTimestamp, host, Input, type PluginContext } from '@hermes/plugin-sdk'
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
  binding?: string
  budget_day?: string
  shared_principal?: boolean
  used?: number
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
const defaultDelay = 5

function delayMinutes(calendar: Calendar) {
  return calendar.mode === 'delay' ? (calendar.delay_minutes ?? defaultDelay) : defaultDelay
}

export function AccountCalendar({ ctx }: { ctx: PluginContext }) {
  const [calendar, setCalendar] = useState<Calendar | null>(null)
  const [delayUnit, setDelayUnit] = useState<DelayUnit>('minute')
  const [delayValue, setDelayValue] = useState(defaultDelay)
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  const selectClass = 'h-10 w-full rounded border bg-background px-3'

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
          setCalendar(value)
          showDelay(delayMinutes(value))
        }
      })
      .catch(error => {
        if (current) {
          setNotice(String(error))
        }
      })

    return () => {
      current = false
    }
  }, [ctx])

  async function save() {
    if (!calendar) {
      return
    }

    setPending(true)

    try {
      const minutes = Math.round(delayValue * { minute: 1, hour: 60, day: 1440 }[delayUnit])

      const next = await ctx.rest<Calendar>(path, {
        method: 'PUT',
        body: {
          account: calendar.account,
          ...(calendar.binding ? { binding: calendar.binding } : {}),
          revision: calendar.revision,
          mode: 'delay',
          timezone: calendar.timezone,
          limit: calendar.limit,
          slots: calendar.slots,
          delay_minutes: minutes
        }
      })

      setCalendar({ ...next, queue: calendar.queue })
      showDelay(delayMinutes(next))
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
        {calendar?.budget_day && <p className="text-xs text-muted-foreground">
          {calendar.budget_day} 已占用 {calendar.used} 个发布名额。{calendar.shared_principal
            ? '同一小红书账号在不同窗口和业务中共享排期与上限。'
            : '尚未确认实际账号，仅显示当前账号位置的设置与用量。'}
        </p>}
      </div>
      {calendar && (
        <fieldset className="space-y-4" disabled={pending}>
          <div className="grid max-w-3xl items-end gap-x-4 gap-y-4 sm:grid-cols-2">
            <label className="grid min-w-0 gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">排期方式</span>
              <select className={selectClass} disabled value="delay">
                {/* <option value="fixed">固定发布时间</option> */}
                <option value="delay">审核通过后延迟发布</option>
              </select>
            </label>
            <label className="grid min-w-0 gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">发布时区</span>
              <Input
                className="h-10"
                onChange={e => setCalendar({ ...calendar, timezone: e.target.value })}
                value={calendar.timezone}
              />
            </label>
            <div className="grid min-w-0 gap-1.5">
              <label className="text-xs font-medium text-muted-foreground" htmlFor="publication-delay">
                审核通过后延迟
              </label>
              <span className="grid h-10 grid-cols-[minmax(90px,1fr)_96px] overflow-hidden rounded border bg-background">
                <Input
                  className="h-full rounded-none border-0"
                  id="publication-delay"
                  min={1}
                  onChange={event => setDelayValue(Number(event.target.value))}
                  type="number"
                  value={delayValue}
                />
                <select
                  aria-label="延迟单位"
                  className="h-full w-full border-0 border-l bg-background px-3"
                  onChange={event => setDelayUnit(event.target.value as DelayUnit)}
                  value={delayUnit}
                >
                  <option value="minute">分钟</option>
                  <option value="hour">小时</option>
                  <option value="day">天</option>
                </select>
              </span>
            </div>
            <label className="grid min-w-0 gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">每日发布上限</span>
              <Input
                className="h-10"
                max={1000}
                min={0}
                onChange={e => setCalendar({ ...calendar, limit: Number(e.target.value) })}
                type="number"
                value={calendar.limit}
              />
            </label>
          </div>
          {calendar.revision > 0 && calendar.mode !== 'delay' && (
            <p className="text-sm text-muted-foreground">
              当前账号仍按 {calendar.slots.join('、')} 排期。保存后，新审核通过的稿件将延迟发布。
            </p>
          )}
          <div className="flex items-center justify-start">
            <Button disabled={pending} onClick={() => void save()}>
              {pending ? '保存中…' : '保存账号排期'}
            </Button>
          </div>
        </fieldset>
      )}
      {calendar && (
        <p className="text-sm text-muted-foreground">
          延迟从审核通过时开始计算。若额度或账号已占用，稿件会顺延至下一个可用时间。
          同一账号的所有主题共用此上限，每个主题还受运营计划中的图文发布上限约束。
        </p>
      )}
      {calendar?.queue?.map(draft => (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t pt-2 text-sm" key={draft.content_id}>
          <Button
            onClick={() => {
              const params = new URLSearchParams({ tab: 'pending', record: draft.content_id })

              if (draft.business_id && draft.topic_id) {
                params.set('business_id', draft.business_id)
                params.set('topic_id', draft.topic_id)
              }

              host.navigate('/content?' + params)
            }}
            variant="link"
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
