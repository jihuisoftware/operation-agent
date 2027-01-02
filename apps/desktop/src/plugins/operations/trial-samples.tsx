import { Button, Input } from '@hermes/plugin-sdk'
import { type ReactNode, useState } from 'react'

import { SampleFields } from './metric-samples'
import { TrialReading } from './trial-corrections'
import type { TrialDraft } from './trial-record'

interface Props {
  row: TrialDraft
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

const blank = { name: '', definition: '', unit: '', day: '', value: '', window_hours: '' }

export function TrialSamples({ row, account, attribution, change }: Props) {
  const { sampling:review, publication_day:earliest } = row
  const [sample, setSample] = useState(blank)
  const [surface, setSurface] = useState('')
  const [time, setTime] = useState('')
  const [local, setLocal] = useState(false)
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const useLocal = Boolean(local && review && zone !== review.timezone)
  const dirty = Object.values(sample).some(Boolean) || Boolean(surface)
  const corrections = row.restored_trial || row.inactive_trial || row.after_handoff ? undefined : review?.corrections

  function clear() {
    setSample(blank)
    setTime('')
    setSurface('')
    setLocal(false)
  }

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

  const readings = row.measurements?.map(item => <TrialReading disabled={dirty} item={item} key={item.id}
    submit={data => change('correct_sample', data)} version={corrections?.[item.id]} />)

  if (row.restored_trial) { return <>{readings}<p className="text-sm">迁移的试运营记录 · 仅供核对，未恢复平台授权或试运营计划。请在本主题重新验证网站的搜索和正文读取步骤。</p></> }

  if (row.inactive_trial) { return <>{readings}<p>保留原登记与指标，仅供核对。</p></> }

  return <>{readings}<form className="flex flex-wrap gap-2" onSubmit={e => {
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
    {dirty && corrections && Object.keys(corrections).length > 0 && <Button className="self-end"
      onClick={clear} type="button" variant="ghost">清空待登记读数</Button>}
  </form></>
}
