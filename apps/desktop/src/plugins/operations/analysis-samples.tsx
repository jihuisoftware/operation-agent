import { Button, usePluginI18n } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { analysisSamplesZh } from './analysis-samples-zh'
import type { SampleComparison, TermChange } from './analysis-types'
import { SourcePagination } from './source-pagination'

type Message = keyof typeof analysisSamplesZh
type Translate = (key: Message, ...args: unknown[]) => string
type View = 'keywords' | 'categories' | 'sites'
const pageSize = 10
const views: View[] = ['keywords', 'categories', 'sites']

interface TableProps {
  label: string
  columns: string[]
  rows: (string | number)[][]
}

function SampleTable({ label, columns, rows }: TableProps) {
  return (
    <div className="overflow-x-auto">
      <table aria-label={label} className="w-full text-right text-xs tabular-nums">
        <thead className="text-muted-foreground">
          <tr>{columns.map(column => (
            <th className="whitespace-nowrap py-2 pl-4 font-medium first:pl-0 first:text-left" key={column} scope="col">{column}</th>
          ))}</tr>
        </thead>
        <tbody>
          {rows.map(([name, ...values]) => (
            <tr key={name}>
              <th className="max-w-56 py-2 text-left font-medium wrap-anywhere" scope="row">{name}</th>
              {values.map((value, index) => <td className="whitespace-nowrap py-2 pl-4" key={columns[index + 1]}>{value}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function signed(n: number) {
  return n > 0 ? `+${n}` : String(n)
}

function termCells(row: TermChange, t: Translate) {
  const period = (n: number, share: number | null) => share === null ? t('missing') : `${n} · ${share}%`
  const growth = row.growth_pct === null ? t(row.status === 'new' ? 'new' : 'unavailable') : `${signed(row.growth_pct)}%`
  const delta = row.change_pp === null ? t('unavailable') : t('points', signed(row.change_pp))

  return [row.name, period(row.previous, row.previous_share_pct), period(row.count, row.share_pct),
    row.small_sample ? growth + ' · ' + t('small') : growth, delta, row.days]
}

interface AnalysisSamplesProps {
  sample: SampleComparison
}

export function AnalysisSamples({ sample }: AnalysisSamplesProps) {
  const translate = usePluginI18n('operations')
  const t: Translate = (key, ...args) => translate('analysisSamples.' + key, ...args)
  const [view, setView] = useState<View>('keywords')
  const [page, setPage] = useState(1)
  const start = (page - 1) * pageSize
  const totalPages = Math.ceil(sample[view].length / pageSize)
  const pct = (value: number | null) => value === null ? t('missing') : `${value}%`
  const periods = ['current', 'previous'] as const

  const columns: Message[] = view === 'sites'
    ? ['site', 'collected', 'read', 'organized', 'effective', 'yield']
    : [view === 'keywords' ? 'term' : 'category', 'previous', 'current', 'growth', 'change', 'days']

  const rows = view === 'sites'
    ? sample.sites.slice(start, start + pageSize).map(row =>
        [row.name, row.collected, row.read, row.organized, row.effective,
          pct(row.effective_pct) + (row.small_sample ? ' · ' + t('small') : '')])
    : sample[view].slice(start, start + pageSize).map(row => termCells(row, t))

  return (
    <section aria-label={t('title')} className="min-w-0 space-y-3">
      <h3 className="font-medium">{t('title')}</h3>
      <SampleTable
        columns={[t('coveragePeriod'), t('effective'), t('domains'), t('coverage'), t('duplicate'), t('yield')]}
        label={t('title')}
        rows={periods.map(key => {
          const item = sample[key]

          return [t(key), item.effective, item.sites, `${item.days} / ${item.period_days}`, pct(item.duplicate_pct), pct(item.effective_pct)]
        })}
      />
      <p className="text-xs text-muted-foreground">{t('note')}</p>
      {periods.map(key => sample[key].warnings.length > 0 && (
        <p className="text-xs" key={key}>{t(key)} · {sample[key].warnings.join('。')}</p>
      ))}
      <div className="flex flex-wrap gap-2 pt-2">
        {views.map(option => (
          <Button aria-pressed={option === view} key={option} onClick={() => { setView(option); setPage(1) }} size="sm"
            variant={option === view ? 'secondary' : 'ghost'}>{t(option)}</Button>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">{t(view === 'sites' ? 'siteNote' : 'termNote')}</p>
      {rows.length
        ? <SampleTable columns={columns.map(key => t(key))} label={t(view)} rows={rows} />
        : <p className="text-sm text-muted-foreground">{t('empty')}</p>}
      {totalPages > 1 && <SourcePagination key={view} label={t('pages')} onPageChange={setPage} page={page} totalPages={totalPages} />}
    </section>
  )
}
