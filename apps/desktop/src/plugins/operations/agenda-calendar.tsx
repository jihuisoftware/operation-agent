import { Button, Codicon } from '@hermes/plugin-sdk'

import { type Agenda, duration, hasIssue, planned, taskTitle } from './agenda-model'

interface WeekProps {
  data: Agenda
  selected: string
  select: (day: string) => void
  shift: (offset: number) => void
  offset: number
  issuesOnly: boolean
  toggleIssues: () => void
}

export function Week({ data, selected, select, shift, offset, issuesOnly, toggleIssues }: WeekProps) {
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
          disabled={offset >= 520}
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
          const runs = data.runs.filter(r => r.day === day)
          const releases = day >= today ? data.releases.filter(r => r.day === day).length : 0
          const active = selected === day

          return (
            <button
              aria-label={day}
              aria-pressed={active}
              className={
                'min-w-0 rounded-lg border py-2 text-xs transition-colors ' +
                (active ? 'border-primary bg-primary/5 text-primary' : 'border-(--ui-stroke-tertiary) hover:bg-muted')
              }
              key={day}
              onClick={() => select(day)}
              type="button"
            >
              <span>{day === today ? '今天' : '周' + '一二三四五六日'[index]}</span>
              <span className="my-1 block text-lg font-semibold tabular-nums">{Number(day.slice(-2))}</span>
              <DaySummary
                count={runs.length}
                issues={runs.filter(hasIssue).length}
                planned={planned(data, day)}
                releases={releases}
              />
            </button>
          )
        })}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-semibold">{selected === data.today ? '今天 · ' + selected : selected}</h2>
        {selected <= data.today && (
          <Button
            aria-pressed={issuesOnly}
            onClick={toggleIssues}
            size="sm"
            variant={issuesOnly ? 'secondary' : 'outline'}
          >
            {issuesOnly && <Codicon name="check" />}
            只看异常
          </Button>
        )}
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

interface DaySummaryProps {
  count: number
  issues: number
  releases: number
  planned: boolean
}

function DaySummary({ count, issues, releases, planned }: DaySummaryProps) {
  if (issues) {
    return <span className="block font-medium text-(--ui-orange)">异常 {issues}</span>
  }

  if (releases) {
    return (
      <span className="block">
        {releases} 篇<span className="hidden @[30rem]:inline">排期</span>
      </span>
    )
  }

  if (count) {
    return (
      <span className="block">
        {count} 条<span className="hidden @[30rem]:inline">记录</span>
      </span>
    )
  }

  return <span className="block">{planned ? '按计划' : '—'}</span>
}
