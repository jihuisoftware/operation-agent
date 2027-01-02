import {
  Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, formatTimestampMinute, Input
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type MetricSample, SampleTime } from './metric-samples'

export interface Measurement extends MetricSample {
  day: string
  id: string
  name: string
  value: number
  unit: string
  definition: string
  window_hours?: number | null
  corrections?: { before: number; after: number; at: string }[]
}

interface Props {
  item: Measurement
  version?: string
  disabled: boolean
  submit: (fields: Record<string, string>) => Promise<void>
}

function Correction({ item, version, disabled, submit }: Props & { version: string }) {
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState('')
  const next = Number(value)
  const valid = value.trim() !== '' && Number.isFinite(next) && Math.abs(next) < 2 ** 53 && next !== item.value

  function confirm() {
    if (!valid || disabled) { return }
    setOpen(false)
    void submit({ metric_id: item.id, report_version: version, confirmed: 'yes', value })
  }

  return <>
    <Button aria-label={'更正读数 · ' + item.name + ' · ' + item.day} disabled={disabled}
      onClick={() => { setValue(''); setOpen(true) }} size="inline" variant="link">更正读数</Button>
    {open && <Dialog onOpenChange={setOpen} open>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>更正「{item.name}」的读数</DialogTitle>
          <DialogDescription>仅用于改正录入错误。观察日期、口径和采样时刻不变。新的采样请另行登记。</DialogDescription>
        </DialogHeader>
        <p className="text-sm">{item.day} · {item.definition} · 观察 {item.window_hours} 小时
          <SampleTime sample={item} />
        </p>
        <label className="space-y-1 text-sm">更正后的数值
          <Input onChange={event => setValue(event.target.value)} required step="any" type="number" value={value} />
        </label>
        <p aria-live="polite" className="font-medium">{item.value}{item.unit}{valid && ' → ' + next + item.unit}</p>
        <p className="text-sm text-muted-foreground">原值会保留在更正记录中。依赖旧读数的判断可能停用，已确认的任务保持不变。</p>
        <div className="flex justify-end gap-2">
          <Button onClick={() => setOpen(false)} variant="ghost">取消</Button>
          <Button disabled={!valid || disabled} onClick={confirm}>确认更正</Button>
        </div>
      </DialogContent>
    </Dialog>}
  </>
}

export function TrialReading({ item, version, disabled, submit }: Props) {
  return <div className="space-y-1">
    <p>{item.day} · {item.name} {item.value}{item.unit} · {item.definition} · {item.window_hours ? `观察 ${item.window_hours} 小时` : '观察时长未记录'}
      <SampleTime sample={item} />
    </p>
    <div className="flex flex-wrap items-start gap-3 text-xs">
      {!!item.corrections?.length && <details>
        <summary className="cursor-pointer">更正记录 · {item.corrections.length} 次</summary>
        <ol className="space-y-1 pt-1">
          {item.corrections.map((step, index) => <li key={index}>
            {step.before}{item.unit} → {step.after}{item.unit} · <time dateTime={step.at}>{formatTimestampMinute(step.at)}</time>
          </li>)}
        </ol>
      </details>}
      {version && <Correction disabled={disabled} item={item} key={version} submit={submit} version={version} />}
    </div>
  </div>
}
