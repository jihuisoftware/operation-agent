export interface MetricSample {
  surface?: string | null
  observed_at?: string
  observation_timezone?: string
}

interface Props {
  sample?: MetricSample | null
  latest?: boolean
}

export interface SampleRange {
  first: string
  last: string
}

function localTime(iso: string, zone?: string) {
  const instant = new Date(iso)

  if (zone) {
    try {
      const clock = instant.toLocaleString('zh-CN', { timeZone: zone, hourCycle: 'h23', hour:'2-digit', minute:'2-digit' })

      return <time dateTime={iso}>{clock}（{zone}）</time>
    } catch {
      // A different desktop may not have this IANA zone installed.
      return <time dateTime={iso}>{instant.toISOString()}</time>
    }
  }

  return <time dateTime={iso}>{instant.toLocaleString('zh-CN', { timeZoneName: 'short' })}</time>
}

export function TrialTimes({ times }: { times?: SampleRange | null }) {
  if (times === null) {return <span>仅按经营日期核对</span>}

  if (!times || !(Date.parse(times.first) <= Date.parse(times.last))) {
    return <span>历史记录未保留采样时刻</span>
  }

  return (
    <span>
      采样时刻 · {localTime(times.first)}
      {times.first !== times.last && <> 至 {localTime(times.last)}</>}
    </span>
  )
}

export function SampleTime({ sample, latest }: Props) {
  if (!sample?.observed_at) {return null}
  const instant = new Date(sample.observed_at)

  if (!Number.isFinite(instant.valueOf())) {return null}

  const source = sample.surface === 'web' ? '网页' : sample.surface === 'app' ? '手机' : '来源未注明'

  return (
    <span className="block text-xs text-muted-foreground">
      {latest ? '最近采样' : '采样'} · {source} {localTime(sample.observed_at, sample.observation_timezone)}
    </span>
  )
}

interface FieldsProps {
  clockMode?: 'topicTime' | 'localDateTime'
  surface: string
  time: string
  setSurface: (value: string) => void
  setTime: (value: string) => void
}

export function SampleFields({ surface, time, setSurface, setTime, clockMode }: FieldsProps) {
  return (
    <>
      <label className="flex flex-col gap-1 text-sm">
        采样端
        <select
          aria-label="采样端"
          className="rounded border bg-background p-2"
          onChange={event => setSurface(event.target.value)}
          value={surface}
        >
          <option value="">只记日期</option>
          <option value="web">网页</option>
          <option value="app">手机 App</option>
        </select>
      </label>
      {surface && (
        <label className="flex flex-col gap-1 text-sm">
          {clockMode === 'localDateTime' ? '本机采样日期和时刻' : clockMode === 'topicTime' ? '采样时刻（主题时区）' : '采样时刻（本机时间）'}
          <input
            className="rounded border bg-background p-2"
            onChange={event => setTime(event.target.value)}
            required
            type={clockMode === 'localDateTime' ? 'datetime-local' : 'time'}
            value={time}
          />
        </label>
      )}
    </>
  )
}
