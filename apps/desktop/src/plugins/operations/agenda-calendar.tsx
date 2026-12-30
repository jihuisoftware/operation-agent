import { Button, Codicon } from '@hermes/plugin-sdk'

import { type Agenda, duration, planned, taskTitle } from './agenda-model'

interface WeekProps {
  data: Agenda
  selected: string
  select: (day: string) => void
  shift: (offset: number) => void
  offset: number
  history: boolean
}

export function Week({ data, selected, select, shift, offset, history }: WeekProps) {
  const { days, today } = data

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          aria-label="上一周"
          disabled={offset <= -520}
          onClick={() => shift(offset - 1)}
          size="sm"
          variant="outline"
        >
          <Codicon name="chevron-left" />
        </Button>
        <span className="text-sm font-medium tabular-nums">
          {days[0]} 至 {days[6].slice(5)}
        </span>
        <Button
          aria-label="下一周"
          disabled={offset >= (history ? 0 : 520)}
          onClick={() => shift(offset + 1)}
          size="sm"
          variant="outline"
        >
          <Codicon name="chevron-right" />
        </Button>
        <Button
          onClick={() => {
            shift(0)
            select(today)
          }}
          size="sm"
          variant="ghost"
        >
          回到今天
        </Button>
      </div>
      <div className="grid grid-cols-7 gap-1 @lg:gap-2">
        {days.map((day, index) => {
          const count = data.runs.filter(r => r.day === day).length
          const releases = data.releases.filter(r => r.day === day).length
          const active = selected === day

          return (
            <button
              aria-label={day}
              aria-pressed={active}
              className={
                'min-w-0 rounded-lg border py-2 text-xs transition-colors ' +
                (active ? 'border-primary bg-primary/5 text-primary' : 'border-(--ui-stroke-tertiary) hover:bg-muted')
              }
              disabled={history && day > today}
              key={day}
              onClick={() => select(day)}
              type="button"
            >
              <span>{day === today ? '今天' : '周' + '一二三四五六日'[index]}</span>
              <span className="my-1 block text-lg font-semibold tabular-nums">{Number(day.slice(-2))}</span>
              <span className="block @[30rem]:hidden">
                {!history && releases ? releases + ' 篇' : count ? count + ' 条' : '—'}
              </span>
              <span className="hidden @[30rem]:block">
                {!history && releases
                  ? releases + ' 篇排期'
                  : count
                    ? count + ' 条记录'
                    : !history && planned(data, day)
                      ? '按计划'
                      : '—'}
              </span>
            </button>
          )
        })}
      </div>
    </section>
  )
}

export function Forecast({ day, data }: { day: string; data: Agenda }) {
  if (!planned(data, day)) {
    return null
  }

  const stages = data.modules.filter(m =>
    ['research', 'peer_study', 'organize', 'topics', 'content', 'dm', 'follow', 'comments', 'report'].includes(m)
  )

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg bg-muted/40 px-4 py-3 text-sm">
      <Codicon name="clock" />
      <span className="mr-2 font-medium">{data.window.join(' – ')}</span>
      {stages.map(stage => (
        <span className="rounded border border-(--ui-stroke-tertiary) bg-background px-2 py-1 text-xs" key={stage}>
          {stage === 'dm' ? '每 ' + duration(data.interval) + '检查通知' : taskTitle(stage, stage)}
        </span>
      ))}
    </div>
  )
}
