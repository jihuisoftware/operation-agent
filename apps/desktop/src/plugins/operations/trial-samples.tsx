import { Button, Input } from '@hermes/plugin-sdk'
import { type ReactNode, useState } from 'react'

import { SampleFields } from './metric-samples'
import type { Reporting } from './trial-publication'

interface Props {
  review?: Reporting
  earliest?: string
  account: ReactNode
  attribution: Record<string, string>
  change: (action: string, fields: Record<string, string>) => Promise<void>
}

const fields = [
  ['day', '观察日期', 'date'],
  ['window_hours', '观察时长（小时）', 'number'],
  ['name', '指标名称', 'text'],
  ['value', '数值', 'number'],
  ['unit', '单位', 'text'],
  ['definition', '统计口径', 'text']
] as const

export function TrialSamples({ review, earliest, account, attribution, change }: Props) {
  const [sample, setSample] = useState({ name: '', definition: '', unit: '', day: '', value: '', window_hours: '' })
  const [surface, setSurface] = useState('')
  const [time, setTime] = useState('')
  const [local, setLocal] = useState(false)
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const useLocal = Boolean(local && review && zone !== review.timezone)

  function submit() {
    const readings = { ...sample, ...attribution }

    if (!review) {
      const observed: Record<string, string> = surface
        ? { surface, observed_at: new Date(sample.day + 'T' + time).toISOString() }
        : {}

      return change('measure', { ...readings, ...observed })
    }

    const [date, clock] = useLocal ? time.split('T') : [sample.day, time]
    const sourceZone = useLocal ? zone : review.timezone

    return change('sample', { ...readings, report_version: review.version, surface,
      clock: surface ? clock : '', clock_day: surface ? date : '', clock_zone: surface ? sourceZone : '' })
  }

  return <form className="flex flex-wrap gap-2" onSubmit={e => {
    e.preventDefault()
    void submit()
  }}>
    {account}
    {review && <p className="basis-full text-xs text-muted-foreground">
      观察日期按主题时区 {review.timezone} 填写。只知道日期时请选择「只记日期」。
    </p>}
    {fields.map(([key, label, type]) => (
      <label className="flex flex-col gap-1 text-sm" key={key}>
        {label}
        <Input
          max={key === 'day' ? review?.today : undefined}
          maxLength={200}
          min={key === 'window_hours' ? 1 : key === 'day' ? earliest : undefined}
          onChange={e => setSample({ ...sample, [key]: e.target.value })}
          required={key !== 'unit'}
          step={key === 'window_hours' ? 1 : key === 'value' ? 'any' : undefined}
          type={type}
          value={sample[key]}
        />
      </label>
    ))}
    <SampleFields clockMode={review ? useLocal ? 'localDateTime' : 'topicTime' : undefined} setSurface={setSurface} setTime={setTime} surface={surface}
      time={time} />
    {surface && review && zone !== review.timezone && <label className="flex items-center gap-2 text-sm">
      <input checked={useLocal} onChange={event => {
        setLocal(event.target.checked)
        setTime('')
      }} type="checkbox" />
      按本机时区填写采样日期和时刻（{zone}）
    </label>}
    <Button className="self-end" type="submit">登记指标</Button>
  </form>
}
