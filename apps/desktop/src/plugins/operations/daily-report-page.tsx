import { Button, formatTimestampMinute, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { BusinessByline } from './assistant-avatar'
import { DataDialog, ReportVersions } from './data-dialog'
import { ReportCard } from './report-card'
import { ReportDateCalendar } from './report-date-calendar'
import { type CloseReceipt, type MissingReport, ReportReceipt, ReportRecovery } from './report-recovery'
import type { RecordRow } from './types'
import { recentRunsLink, UNVERIFIED_HISTORY_PATH } from './workspace-navigation'
import { $workspaces, ownerKey, scopePath } from './workspace-state'

interface Version {
  id: string
  created: string
  kind: 'daily' | 'manual' | 'debug'
  phase?: string
  attempt?: number
}
interface Evidence {
  id: string
  source: string
  value: number
  content_id: string
  title?: string
}
interface Daily extends RecordRow {
  day: string
  close_receipt?: CloseReceipt
  revisions?: { id: string; markdown: string; reason: string; actor: string; at: string }[]
  headline?: string
  blockers?: { title: string; detail: string }[]
  follow_up?: { id: string; kind: string; state: string }[]
  effect_review?: {
    suggestions: {
      text: string
      name: string
      definition: string
      unit: string
      window_hours?: number
      sample_size?: number
      missing?: number
      platform?: string
      account_id?: string
      evidence: Evidence[]
    }[]
    reason: string
  }
}
interface History {
  days: string[]
  versions: Version[]
  report: Daily | null
  recovery?: MissingReport[]
}
const kinds = { daily: '日常运营', manual: '手动执行', debug: '调试记录' }
const localDate = (day: string) => new Date(day + 'T00:00:00').getTime()

export function DailyReportPage({
  ctx,
  initialRecord,
  embedded = false
}: {
  ctx: PluginContext
  initialRecord: string
  embedded?: boolean
}) {
  const workspace = useValue($workspaces)[ownerKey(useValue(host.state.requestOwner))]
  const scope = workspace?.selected
  const topic = workspace?.catalog?.topics.find(t => t.id === scope?.topic_id)
  const business = workspace?.catalog?.businesses.find(b => b.id === scope?.business_id)
  const go = (path: string) => host.navigate(scope ? scopePath(path, scope) : path)
  const [query, setQuery] = useState(() => new URLSearchParams({ record: initialRecord }).toString())
  const [revision, setRevision] = useState(0)
  const [data, setData] = useState<History | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    setData(null)
    setError('')
    void ctx.rest<History>('/reports/reader?' + query).then(
      value => {
        if (live) {
          setData(value)
        }
      },
      reason => {
        if (live) {
          setError(String(reason))
        }
      }
    )

    return () => {
      live = false
    }
  }, [ctx, query, revision])
  const row = data?.report

  return (
    <main aria-label="日报与复盘" className="mx-auto max-w-4xl space-y-4 p-5 text-sm">
      <header className="flex flex-wrap items-center gap-3">
        {!embedded && (
          <>
            <Button onClick={() => go('/overview')} variant="ghost">
              返回首页
            </Button>
            <h1 className="text-xl font-semibold">日报与复盘</h1>
          </>
        )}
        {business && <BusinessByline businessId={business.id} ctx={ctx} />}
        {topic && business && (
          <span>
            {business.name} / {topic.name}
          </span>
        )}
        <Button onClick={() => setRevision(n => n + 1)} variant="ghost">
          刷新
        </Button>
      </header>
      {error && (
        <p role="alert">
          {error}{' '}
          <Button onClick={() => setQuery('')} variant="link">
            查看最近报告
          </Button>
        </p>
      )}
      {!data && !error && <p role="status">正在读取日报…</p>}
      {!!data?.recovery?.length && (
        <ReportRecovery ctx={ctx} go={go} items={data.recovery} refresh={() => setRevision(n => n + 1)} />
      )}
      {data && !row && !data.recovery?.length && <p>当前主题暂无报告。</p>}
      {data && row && (
        <>
          <div className="flex flex-wrap items-end gap-3">
            <ReportDateCalendar
              days={data.days.map(localDate)}
              onSelect={value => {
                const day = data.days.find(d => localDate(d) === value)

                if (day) {
                  setQuery(new URLSearchParams({ day }).toString())
                }
              }}
              selectedDay={localDate(row.day)}
            />
            <label className="grid gap-2">
              当日版本
              <select
                className="max-w-full rounded border bg-background p-2"
                onChange={e => setQuery(new URLSearchParams({ record: e.target.value }).toString())}
                value={row.id}
              >
                {(Object.keys(kinds) as Version['kind'][]).map(kind => {
                  const versions = data.versions.filter(v => v.kind === kind)

                  return (
                    versions.length > 0 && (
                      <optgroup key={kind} label={kinds[kind]}>
                        {versions.map((v, i) => (
                          <option key={v.id} value={v.id}>
                            {kinds[kind]} · {formatTimestampMinute(v.created)}
                            {v.phase === 'paused' && ' · 暂停'}
                            {v.attempt ? ` · 恢复 ${v.attempt}` : ''}
                            {versions.length > 1 && ` · 版本 ${versions.length - i}`}
                          </option>
                        ))}
                      </optgroup>
                    )
                  )
                })}
              </select>
            </label>
          </div>
          <ReportOutcome go={go} row={row} />
          {row.effect_review && (
            <section className="space-y-2">
              <h2 className="font-semibold">效果复盘</h2>
              {row.effect_review.suggestions.length ? (
                row.effect_review.suggestions.map((s, i) => (
                  <div className="flex flex-wrap items-center gap-2" key={i}>
                    <p className="mr-auto">{s.text}</p>
                    <DataDialog label="查看数据" title={s.name}>
                      <p>
                        {s.platform} {s.account_id} ·{' '}
                        {s.window_hours ? `观察 ${s.window_hours} 小时` : '观察时长未记录'}
                        {s.sample_size !== undefined && ` · 有效 ${s.sample_size} 篇`}
                        {s.missing !== undefined && ` · 缺失 ${s.missing} 篇`}
                      </p>
                      <ul>
                        {s.evidence.map(e => (
                          <li key={e.id}>
                            {e.title ? (
                              <Button
                                onClick={() => go('/content?tab=drafts&record=' + encodeURIComponent(e.content_id))}
                                variant="link"
                              >
                                {e.title}
                              </Button>
                            ) : (
                              e.content_id
                            )}{' '}
                            · {s.name} {e.value} {s.unit} · {e.source}（{s.definition}，{e.id}）
                          </li>
                        ))}
                      </ul>
                    </DataDialog>
                  </div>
                ))
              ) : (
                <p>
                  {row.effect_review.reason}。{' '}
                  {!business?.archived && !topic?.archived && (
                    <Button onClick={() => go('/materials?tab=business&import=metrics')} variant="link">
                      导入指标
                    </Button>
                  )}
                </p>
              )}
            </section>
          )}
          <ReportCard ctx={ctx} key={row.id} openReport row={row} />
        </>
      )}
    </main>
  )
}

interface OutcomeProps {
  row: Daily
  go: (path: string) => void
}

function ReportOutcome({ row, go }: OutcomeProps) {
  return (
    <>
      {row.close_receipt && <ReportReceipt receipt={row.close_receipt} />}
      <ReportVersions items={row.revisions} />
      {row.headline && <p className="text-base font-medium">{row.headline}</p>}
      {Boolean(row.blockers?.length) && (
        <section>
          <h2 className="font-semibold">生成时需处理</h2>
          <ul>
            {row.blockers?.map((b, i) => (
              <li key={i}>
                {b.title} · {b.detail}
              </li>
            ))}
          </ul>
          <Button onClick={() => go(recentRunsLink())} variant="link">
            查看当前主题的执行记录
          </Button>
        </section>
      )}
      {Boolean(row.follow_up?.length) && (
        <section className="flex flex-wrap items-center gap-2">
          <h2 className="font-medium">待跟进 · {row.follow_up?.length}</h2>
          {row.follow_up?.map((a, i) => {
            const path =
              a.kind === 'publish'
                ? '/content?tab=published'
                : a.kind === 'comment'
                  ? '/interactions?tab=comment'
                  : ['submitted', 'unknown'].includes(a.state)
                    ? UNVERIFIED_HISTORY_PATH
                    : null

            return path ? (
              <Button key={a.id} onClick={() => go(path + '&record=' + encodeURIComponent(a.id))} variant="link">
                {a.kind === 'publish' ? '发布' : a.kind === 'comment' ? '评论' : '待核对'}记录 {i + 1}
              </Button>
            ) : (
              <p key={a.id}>核对动作 {a.id}，详见完整详情。</p>
            )
          })}
        </section>
      )}
    </>
  )
}
