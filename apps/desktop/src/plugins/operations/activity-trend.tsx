import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { Problem } from './simple-problem'

export interface ActivityDay {
  day: string
  published: number
  interactions: number
}

export function ActivityTrend({ days }: { days: ActivityDay[] }) {
  const [metric, select] = useState<'published' | 'interactions'>('published')
  const max = Math.max(1, ...days.map(row => row[metric]))
  const total = days.reduce((sum, row) => sum + row[metric], 0)

  return (
    <section className="space-y-4 rounded-xl border border-(--ui-stroke-tertiary) p-4 text-sm">
      <header className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto font-semibold">
          近 7 天 · {metric === 'published' ? '已发布 ' + total + ' 篇' : '已完成互动 ' + total + ' 次'}
        </h2>
        <div className="flex gap-1">
          {(['published', 'interactions'] as const).map(key => (
            <Button
              aria-pressed={metric === key}
              key={key}
              onClick={() => select(key)}
              size="sm"
              variant={metric === key ? 'secondary' : 'ghost'}
            >
              {key === 'published' ? '发稿' : '互动'}
            </Button>
          ))}
        </div>
      </header>
      {total ? (
        <ol className="grid grid-cols-7 items-end gap-1">
          {days.map(({ day, ...values }) => (
            <li className="flex flex-col items-center gap-1 text-xs tabular-nums" key={day}>
              <span>{values[metric]}</span>
              <span
                className="w-2/3 max-w-10 rounded-t bg-primary/70"
                style={{ height: (values[metric] / max) * 72 }}
              />
              <span className="text-muted-foreground">{day.slice(5).replace('-', '/')}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="py-5 text-center text-muted-foreground">
          暂无已确认的{metric === 'published' ? '发布' : '互动'}记录
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        按本主题的执行日期统计{metric === 'interactions' ? '，只计算账号发出的互动。' : '。'}
      </p>
    </section>
  )
}

export function ActivityPage({ ctx }: { ctx: PluginContext }) {
  const [days, setDays] = useState<ActivityDay[]>()
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    void ctx.rest<ActivityDay[]>('/operator/activity').then(
      value => {
        if (live) {
          setDays(value)
        }
      },
      e => {
        if (live) {
          setError(String(e))
        }
      }
    )

    return () => {
      live = false
    }
  }, [ctx])

  return (
    <div className="p-5">
      {error ? <Problem error={error} /> : days ? <ActivityTrend days={days} /> : <p role="status">正在读取数据…</p>}
    </div>
  )
}
