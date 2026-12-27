import { Button } from '@hermes/plugin-sdk'

import { type MetricSample, SampleTime } from './metric-samples'

export interface Reading extends MetricSample {
  day: string
  name: string
  definition: string
  window_hours: number
  unit: string
  value: number | null
  conflict: boolean
}

interface Props {
  metrics?: Reading[]
  reuse?: (item: Reading) => void
  timezone?: string
}

function readingValue(reading: Reading) {
  if (reading.conflict) { return '同一时刻读数冲突，待核对' }

  return reading.value === null ? '缺少读数' : `${reading.value}${reading.unit}`
}

export function PostReadings({ metrics, reuse, timezone }: Props) {
  if (!metrics?.length) { return null }

  return <ul aria-label="原稿公开指标" className="space-y-1 text-xs text-muted-foreground">
    {metrics.map(item => <li className="break-words" key={JSON.stringify([item.name, item.definition, item.unit, item.window_hours])}>
      <span className="text-foreground">{item.name} · {readingValue(item)}</span>
      <span> · {item.window_hours} 小时 · {item.day} · {item.definition}</span>
      {timezone && item.observed_at
        ? <time className="block" dateTime={item.observed_at}>采样 · {new Date(item.observed_at).toLocaleString('zh-CN', { timeZone: timezone })} · {timezone}</time>
        : <SampleTime sample={item} />}
      {reuse && <Button onClick={() => reuse(item)} size="sm" type="button" variant="link">沿用口径</Button>}
    </li>)}
  </ul>
}
