import { Button, Codicon } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { AnalysisSamples } from './analysis-samples'
import type { AnalysisReport, Metric } from './analysis-types'
import { DataDialog } from './data-dialog'

type Sources = NonNullable<AnalysisReport['sources']>

const summaries = [
  ['read', '读到的资料', 'book'],
  ['organized', '已整理', 'folder'],
  ['failed', '读取失败', 'warning']
]

const charts = [
  ['trend', '每日采集'],
  ['categories', '资料分类'],
  ['keywords', '热门关键词'],
  ['platforms', '来源网站']
] as const

function SourceSummary({ sources }: { sources: Sources }) {
  return (
    <div className="grid grid-cols-3 gap-2 @lg:gap-4">
      {summaries.map(([key, title, icon]) => (
        <div className="min-w-0 space-y-2 rounded-lg border border-(--ui-stroke-tertiary) p-2.5 @md:p-4" key={key}>
          <h3 className="flex items-center gap-1.5 text-xs text-(--ui-text-secondary)">
            <Codicon
              className={key === 'failed' && sources.counts[key] ? 'text-(--ui-orange)' : 'text-primary'}
              name={icon}
            />
            {title}
          </h3>
          <p className="text-xl font-semibold tabular-nums @md:text-2xl">{sources.counts[key] ?? 0}</p>
          <p className="text-xs text-muted-foreground">上期 {sources.previous[key] ?? 0}</p>
        </div>
      ))}
    </div>
  )
}

function Distribution({ values }: { values: Record<string, number> }) {
  const rows = Object.entries(values).sort((a, b) => b[1] - a[1])
  const max = Math.max(1, rows[0]?.[1] || 0)

  return (
    <ol className="max-h-64 space-y-2 overflow-auto">
      {rows.map(([label, count]) => (
        <li className="grid grid-cols-[minmax(4rem,1fr)_2fr_auto] items-center gap-3 text-xs" key={label}>
          <span className="truncate" title={label}>
            {label}
          </span>
          <div className="rounded-full bg-muted">
            <div className="h-2 rounded-full bg-primary/70" style={{ width: (count / max) * 100 + '%' }} />
          </div>
          <span className="min-w-8 text-right tabular-nums">{count}</span>
        </li>
      ))}
    </ol>
  )
}

function DailyBars({ values }: { values: Record<string, number> }) {
  const rows = Object.entries(values).sort(([a], [b]) => a.localeCompare(b))
  const max = Math.max(1, ...rows.map(([, count]) => count))
  const step = Math.max(1, Math.ceil(rows.length / 7))

  return (
    <ol aria-label="每天采集到的资料" className="flex h-40 items-end gap-1 border-b border-(--ui-stroke-tertiary)">
      {rows.map(([day, count], index) => (
        <li
          aria-label={day + ' · ' + count + ' 条'}
          className="group flex min-w-0 flex-1 flex-col items-center gap-1 text-xs tabular-nums"
          key={day}
          title={day + ' · ' + count + ' 条'}
        >
          <span className={step === 1 ? '' : 'invisible group-hover:visible'}>{count}</span>
          <span
            className="w-3/5 max-w-11 rounded-t-md bg-primary/65 group-hover:bg-primary"
            style={{ height: (count / max) * 96 }}
          />
          <span className="whitespace-nowrap py-1 text-[11px] text-muted-foreground">
            {index % step === 0 ? day.slice(5).replace('-', '/') : '\u00a0'}
          </span>
        </li>
      ))}
    </ol>
  )
}

export function SourceCharts({ sources }: { sources: Sources }) {
  const [selected, choose] = useState<(typeof charts)[number][0]>('trend')
  const available = charts.filter(([id]) => Object.keys(sources[id]).length)
  const active = available.find(([id]) => id === selected)?.[0] || available[0]?.[0]

  return (
    <section className="space-y-4">
      <SourceSummary sources={sources} />
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-1">
          {available.map(([id, label]) => (
            <Button
              aria-pressed={id === active}
              key={id}
              onClick={() => choose(id)}
              size="sm"
              variant={id === active ? 'secondary' : 'ghost'}
            >
              {label}
            </Button>
          ))}
          {sources.sample && (
            <div className="ml-auto">
              <DataDialog label="查看明细" title="采集明细">
                <AnalysisSamples sample={sources.sample} />
              </DataDialog>
            </div>
          )}
        </div>
        {active === 'trend' ? (
          <DailyBars values={sources.trend} />
        ) : (
          active && <Distribution values={sources[active]} />
        )}
        <p className="text-xs text-muted-foreground">以上为采集到的资料，不代表行业规模。</p>
      </div>
    </section>
  )
}

function MetricRow({ metric }: { metric: Metric }) {
  const growth = metric.growth_percent

  return (
    <div className="flex flex-wrap items-center gap-3 py-3 tabular-nums">
      <div className="min-w-28 flex-1">
        <p className="font-medium">{metric.name}</p>
        <p className="text-xs text-muted-foreground">
          {metric.visibility === 'public' ? '可公开' : '内部'} · 上期 {metric.previous ?? '—'}
        </p>
      </div>
      <div className="text-right">
        <p className="font-semibold">
          {metric.value ?? '缺失'} {metric.value != null && <span className="text-xs font-normal">{metric.unit}</span>}
        </p>
        <span className="text-xs text-muted-foreground">
          {growth == null ? '不可比较' : (Number(growth) > 0 ? '+' : '') + Number(growth).toFixed(1) + '%'}
        </span>
      </div>
      <DataDialog description={metric.definition} label="明细" title={metric.name}>
        <p>
          样本 {metric.samples ?? '—'} · 缺失 {metric.missing ?? '—'}
        </p>
        {Object.entries(metric.trend || {}).map(([day, value]) => (
          <p className="flex justify-between border-b py-1" key={day}>
            {day}
            <span>
              {value ?? '缺失'} {value != null && metric.unit}
            </span>
          </p>
        ))}
      </DataDialog>
    </div>
  )
}

export function Metrics({ title, metrics }: { title: string; metrics?: Metric[] }) {
  if (!metrics?.length) {
    return null
  }

  return (
    <section className="space-y-1">
      <h3 className="font-semibold">{title}</h3>
      <div className="divide-y divide-(--ui-stroke-tertiary)">
        {metrics.map(m => (
          <MetricRow key={m.id} metric={m} />
        ))}
      </div>
    </section>
  )
}
