import {
  Badge,
  Button,
  Codicon,
  CopyButton,
  type CronBlueprintOwner,
  formatTimestamp,
  host,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { type ReactNode, useEffect, useMemo, useState } from 'react'

import { AnalysisResults } from './analysis-results'
import { AnalysisSettings } from './analysis-settings'
import type { AnalysisApi, AnalysisCatalog, AnalysisReport, AnalysisRun } from './analysis-types'
import { BusinessDatasets } from './business-datasets'
import { ReportVersionPicker } from './report-version-picker'
import { Problem } from './simple-problem'
import { SourceDetail } from './source-detail'
import { useOwnerContext } from './use-owner-context'
import { scopedWritingLink } from './writing/navigation'

export function AnalysisPage({
  ctx,
  stage,
  initialReport = ''
}: {
  ctx: PluginContext
  stage: 'analytics' | 'industry'
  initialReport?: string
}) {
  const owner = useValue(host.state.requestOwner)

  return (
    <OwnedAnalysisPage
      ctx={ctx}
      initialReport={initialReport}
      key={`${JSON.stringify(owner)}:${stage}`}
      owner={owner}
      stage={stage}
    />
  )
}

function setupReason(data: AnalysisCatalog | null, stage: string, title: string) {
  if (!data) {
    return ''
  }

  if (data.policy.paused) {
    return '每日计划已暂停'
  }

  if (data.policy.enabled === false) {
    return '每日计划尚未启用'
  }

  return data.policy.modules[stage] ? '' : '尚未开启' + title
}

export function OwnedAnalysisPage({
  ctx,
  owner,
  stage,
  initialReport = ''
}: {
  ctx: PluginContext
  owner: CronBlueprintOwner
  stage: 'analytics' | 'industry'
  initialReport?: string
}) {
  const [data, setData] = useState<AnalysisCatalog | null>(null)
  const [tab, setTab] = useState(stage === 'analytics' ? 'overview' : 'content')
  const [reportTab, setReportTab] = useState(tab)
  const [selected, setSelected] = useState(initialReport)
  const [sourceId, setSourceId] = useState<string | null>(null)

  const boundCtx = useOwnerContext(ctx, owner)

  const [report, setReport] = useState<AnalysisReport | null>(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [revision, setRevision] = useState(0)

  const api = useMemo<AnalysisApi>(
    () => (path, body) =>
      boundCtx.rest(`/analysis${path}`, { method: body ? 'POST' : 'GET', body, timeoutMs: body ? 1_800_000 : 15000 }),
    [boundCtx]
  )

  const refresh = () => setRevision(v => v + 1)
  useEffect(() => {
    let disposed = false
    let busy = false

    const load = async () => {
      if (busy) {
        return
      }

      busy = true

      try {
        const value = await api<AnalysisCatalog>('')

        if (!disposed) {
          setData(value)
        }
      } catch (reason) {
        if (!disposed) {
          setError(String(reason))
        }
      } finally {
        busy = false
      }
    }

    void load()
    const timer = setInterval(() => void load(), 5000)

    return () => {
      disposed = true
      clearInterval(timer)
    }
  }, [api, revision])
  const reports = data?.reports.filter(r => r.kind === `${stage}_report`) || []
  const reportId = selected || reports[0]?.id
  useEffect(() => {
    let disposed = false
    setReport(null)

    if (reportId) {
      void api<AnalysisReport>(`/reports/${reportId}`)
        .then(value => {
          if (!disposed) {
            setReport(value)
          }
        })
        .catch(reason => {
          if (!disposed) {
            setError(String(reason))
          }
        })
    }

    return () => {
      disposed = true
    }
  }, [api, reportId, revision])

  const act = async (fn: () => Promise<void>) => {
    setPending(true)
    setError('')

    try {
      await fn()
      refresh()
    } catch (reason) {
      setError(String(reason))
    } finally {
      setPending(false)
    }
  }

  const tabs =
    stage === 'analytics'
      ? [
          ['overview', '分析概览'],
          ['business', '业务数据'],
          ['history', '历史结果']
        ]
      : [
          ['content', '内容运营'],
          ['market', '市场经营'],
          ['history', '证据与历史']
        ]

  const title = stage === 'analytics' ? '数据分析' : '行业分析'
  const setup = setupReason(data, stage, title)

  return (
    <section aria-label={title} className="h-full overflow-auto px-5 py-3 text-sm">
      <div className="mx-auto max-w-6xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <nav aria-label={title + '页签'} className="flex flex-wrap gap-1">
            {tabs.map(([key, label]) => (
              <Button
                aria-pressed={tab === key}
                key={key}
                onClick={() => {
                  if (['overview', 'content', 'market'].includes(key)) {
                    setReportTab(key)
                  }

                  setTab(key)
                }}
                size="sm"
                variant={tab === key ? 'secondary' : 'ghost'}
              >
                {label}
              </Button>
            ))}
          </nav>
          <Button aria-label="刷新" onClick={refresh} size="icon-sm" variant="ghost">
            <Codicon name="refresh" />
          </Button>
        </header>
        {error && <Problem error={error} />}
        {!data && !error && <p>正在读取分析数据…</p>}
        {data && (
          <>
            {tab === 'business' ? (
              <BusinessDatasets api={api} ctx={boundCtx} data={data} saved={refresh} />
            ) : tab === 'history' ? (
              <>
                <ReportVersionPicker
                  loadedReport={report}
                  onOpen={id => {
                    setSelected(id === reports[0]?.id ? '' : id)
                    setTab(reportTab)
                  }}
                  reports={reports}
                  selectedId={reportId}
                />
                <AnalysisHistory act={act} api={api} runs={data.runs.filter(r => r.stage === stage)} />
              </>
            ) : (
              <ReportDisplay
                api={api}
                latestId={reports[0]?.id}
                onLatest={() => setSelected('')}
                onSource={setSourceId}
                report={report}
                reportId={reportId}
                setup={setup}
                topic={data.policy.topic}
                view={tab === 'market' ? 'market' : 'content'}
              >
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <AnalysisSettings api={api} data={data} key={data.settings.version} saved={refresh} />
                    <div className="ml-auto flex flex-wrap items-center gap-2">
                      <AnalysisAction
                        pending={pending}
                        run={version =>
                          void act(async () => {
                            await api(`/run/${stage}`, { version, request_id: crypto.randomUUID() })
                            setSelected('')
                          })
                        }
                        setup={setup}
                        version={data?.version}
                      />
                    </div>
                  </div>
                  {setup && reportId && <p className="text-xs text-muted-foreground">{setup}</p>}
                </div>
              </ReportDisplay>
            )}
          </>
        )}
        {sourceId && (
          <SourceDetail ctx={boundCtx} identity={sourceId} key={sourceId} onClose={() => setSourceId(null)} />
        )}
      </div>
    </section>
  )
}

interface AnalysisActionProps {
  pending: boolean
  setup: string
  version?: number
  run: (version: number) => void
}

function AnalysisAction({ pending, setup, version, run }: AnalysisActionProps) {
  if (setup) {
    return (
      <Button onClick={() => host.navigate(scopedWritingLink('/operator?view=settings&planTab=operations'))}>
        去计划设置
      </Button>
    )
  }

  return (
    <Button disabled={pending || version === undefined} onClick={() => version !== undefined && run(version)}>
      {pending ? '正在分析…' : '立即分析'}
    </Button>
  )
}

interface AnalysisHistoryProps {
  api: AnalysisApi
  runs: AnalysisRun[]
  act: (operation: () => Promise<void>) => Promise<void>
}

function AnalysisHistory({ api, runs, act }: AnalysisHistoryProps) {
  const [logRequest, setLogRequest] = useState<{ runId: string } | null>(null)
  const [logError, setLogError] = useState('')
  const [log, setLog] = useState<{ run: unknown; events: unknown[]; errors: unknown[] } | null>(null)

  useEffect(() => {
    if (!logRequest) {
      return
    }

    let disposed = false
    let busy = false

    const loadLog = async () => {
      if (busy) {
        return
      }

      busy = true

      try {
        const next = await api<{ run: unknown; events: unknown[]; errors: unknown[] }>(`/logs/${logRequest.runId}`)

        if (!disposed) {
          setLogError('')
          setLog(next)
        }
      } catch (reason) {
        if (!disposed) {
          setLogError(String(reason))
        }
      } finally {
        busy = false
      }
    }

    void loadLog()
    const timer = setInterval(() => void loadLog(), 3000)

    return () => {
      disposed = true
      clearInterval(timer)
    }
  }, [api, logRequest])

  if (!runs.length) {
    return null
  }

  return (
    <section className="space-y-3 border-t pt-4">
      <h2 className="font-medium">执行过程与记录</h2>
      {runs.map(run => (
        <article className="space-y-2 border-b border-(--ui-stroke-tertiary) py-3" key={run.id}>
          <div className="flex flex-wrap items-center gap-2">
            <p className="mr-auto">
              {formatTimestamp(run.started)} ·{' '}
              {{
                running: '正在执行',
                completed: '完成',
                needs_attention: '待完善',
                cancelled: '取消',
                failed: '失败',
                skipped: '跳过',
                interrupted: '中断'
              }[run.state] || run.state}{' '}
              · {run.detail}
            </p>
            <div className="flex gap-2">
              <Button
                onClick={() => {
                  if (logRequest?.runId !== run.id) {
                    setLog(null)
                  }

                  setLogError('')
                  setLogRequest({ runId: run.id })
                }}
                size="sm"
                variant="outline"
              >
                {logRequest?.runId === run.id ? '刷新记录' : '查看记录'}
              </Button>
              {run.state === 'running' && (
                <Button
                  onClick={() =>
                    void act(async () => {
                      await api(`/cancel/${run.id}`, {})
                    })
                  }
                  variant="outline"
                >
                  取消本次分析
                </Button>
              )}
            </div>
          </div>
          {logRequest?.runId === run.id && (
            <>
              {logError && <p role="alert">读取执行过程失败：{logError}</p>}
              {!log && !logError && <p role="status">正在读取执行过程…</p>}
              {log && (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-3">
                    <CopyButton label="复制完整过程" text={JSON.stringify(log, null, 2)} />
                    <span>复制完整过程</span>
                    <Button
                      onClick={() => {
                        setLogRequest(null)
                        setLog(null)
                      }}
                      size="sm"
                      variant="ghost"
                    >
                      关闭记录
                    </Button>
                    <CopyButton label="只复制错误" text={JSON.stringify(log.errors, null, 2)} />
                    <span>只复制错误</span>
                    <Badge>{log.events.length} 条记录</Badge>
                  </div>
                  <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words text-xs select-text">
                    {JSON.stringify(log, null, 2)}
                  </pre>
                </div>
              )}
            </>
          )}
        </article>
      ))}
    </section>
  )
}

interface ReportDisplayProps {
  children: ReactNode
  topic: string
  api: AnalysisApi
  report: AnalysisReport | null
  reportId?: string
  latestId?: string
  setup: string
  onLatest: () => void
  onSource: (id: string) => void
  view: 'market' | 'content'
}

function ReportDisplay({
  children,
  topic,
  api,
  report,
  reportId,
  latestId,
  setup,
  onLatest,
  onSource,
  view
}: ReportDisplayProps) {
  return (
    <>
      {latestId && reportId !== latestId ? (
        <div className="flex flex-wrap items-center gap-3 rounded-md bg-primary/5 px-3 py-2 text-sm">
          <span className="mr-auto text-(--ui-text-secondary)">{topic} · 正在查看历史报告</span>
          <Button onClick={onLatest} size="sm" variant="outline">
            返回最新
          </Button>
        </div>
      ) : (
        children
      )}
      {report && report.id === reportId ? (
        <AnalysisResults api={api} key={report.id + ':' + view} onSource={onSource} report={report} view={view} />
      ) : (
        <div className="grid justify-items-center gap-2 rounded-xl bg-muted/30 p-8 text-muted-foreground">
          <Codicon name="graph" size={22} />
          <p>{reportId ? '正在读取报告…' : setup || '还没有报告，点击「立即分析」开始。'}</p>
        </div>
      )}
    </>
  )
}
