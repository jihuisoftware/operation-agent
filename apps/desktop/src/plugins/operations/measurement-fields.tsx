import { Button, Input } from '@hermes/plugin-sdk'

import type { Entry, Selection } from './measurement-requests'
import type { Work } from './weekly-measurements'

export interface Reading {
  day: string
  time: string
  value: string
}

export type Readings = Map<string, Reading>

export function entries(items: Work[], readings: Readings) {
  const selected: Entry[] = []

  for (const item of items) {
    const reading = readings.get(item.action_id)

    if (!reading?.value.trim()) {continue}

    const value = Number(reading.value)

    if (!reading.day || !Number.isFinite(value) || Math.abs(value) >= 2 ** 53) {
      throw Error('请为「' + item.title + '」填写有效的观察日期和读数。')
    }

    selected.push({ action_id: item.action_id, ...reading, value })
  }

  if (!selected.length) {throw Error('请至少填写一篇作品的实际读数。')}

  return selected
}

interface Props {
  items: Work[]
  followup: boolean
  today: string
  common: string
  readings: Readings
  apply: () => void
  change: (key: string, reading: Reading) => void
  update: (day: string) => void
}

export function MeasurementFields({ items, readings, common, today, change, apply, update, followup }: Props) {
  return (
    <div className="space-y-3">
      {!followup && <div className="flex flex-wrap items-end gap-2">
        <label className="grid gap-1 text-sm">
          统一观察日期
          <Input max={today} onChange={e => update(e.target.value)} type="date" value={common} />
        </label>
        <Button disabled={!common} onClick={apply} size="sm" type="button" variant="outline">填入空白日期</Button>
      </div>}
      {!followup && <p className="text-sm text-muted-foreground">仅登记填了读数的作品。未知请留空，实际为零请填 0。请核实每篇的观察时长，采样时刻可留空。</p>}
      {items.map((item, index) => {
        const reading = readings.get(item.action_id) ?? { day: '', time: '', value: '' }
        const edit = (field: keyof Reading, value: string) => change(item.action_id, { ...reading, [field]: value })
        const label = '第 ' + (index + 1) + ' 篇'

        return (
          <fieldset className="space-y-2" key={item.action_id}>
            <legend className="break-words text-sm font-medium">{label} · {item.title}</legend>
            <p className="text-xs text-muted-foreground">
              运营日 {item.day} · {item.state === 'recorded' ? '已有读数 ' + item.value + '，可补充其他实际采样' :
                item.state === 'conflict' ? '原读数有冲突，请先核实来源' : '待补充读数'}
            </p>
            <div className="grid grid-cols-[repeat(auto-fit,minmax(9rem,1fr))] gap-2 text-sm">
              <label>观察日期<Input aria-label={label + '观察日期'} max={today} min={item.day}
                onChange={e => edit('day', e.target.value)} type="date" value={reading.day} /></label>
              <label>采样时刻（选填）<Input aria-label={label + '采样时刻'}
                onChange={e => edit('time', e.target.value)} type="time" value={reading.time} /></label>
              <label>实际读数<Input aria-label={label + '实际读数'} onChange={e => edit('value', e.target.value)}
                placeholder="留空跳过" step="any" type="number" value={reading.value} /></label>
            </div>
          </fieldset>
        )
      })}
    </div>
  )
}

export function MeasurementPreview({ items, preview, unit }: { items: Work[]; preview: Selection; unit: string }) {
  const byId = new Map(items.map(item => [item.action_id, item]))

  return (
    <section aria-label="批量登记预览" className="space-y-3 text-sm">
      <p className="font-medium">新增 {preview.additions} 篇 · 相同读数跳过 {preview.body.items.length - preview.additions} 篇</p>
      <ol className="space-y-3">
        {preview.body.items.map((entry, index) => {
          const item = byId.get(entry.action_id)!
          const row = preview.preview.items[index]

          return (
            <li className="break-words" key={entry.action_id}>
              <strong>第 {index + 1} 篇 · {item.title}</strong>
              <p>运营日 {item.day} · 观察 {entry.day} {entry.time || '未填时刻'} · {entry.value}{unit}</p>
              <p className="text-muted-foreground">{row.state === 'recorded' ? '已登记，跳过' : '将新增'}
                {row.later_sample && ' · 同日另有更晚的采样，复盘优先采用更晚读数'}
                {item.observed_day && item.observed_day > entry.day && ' · 已有更新日期的读数'}
              </p>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
