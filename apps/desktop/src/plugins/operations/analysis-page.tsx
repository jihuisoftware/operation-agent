import {
  Badge,
  Button,
  CopyButton,
  type CronBlueprintOwner,
  formatTimestamp,
  host,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { useEffect, useMemo, useState } from 'react'

import { AnalysisResults } from './analysis-results'
import { AnalysisSettings } from './analysis-settings'
import type { AnalysisApi, AnalysisCatalog, AnalysisReport } from './analysis-types'
import { BusinessDatasets } from './business-datasets'
import { ReportVersionPicker } from './report-version-picker'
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

function setupReason(data: AnalysisCatalog | null, stage: string, title:string) {
  if (!data) {return ''}
  if (data.policy.paused) {return '每日计划已暂停'}
  if (data.policy.enabled === false) {return '每日计划尚未启用'}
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
  const isHistory = tab === 'history'
  const [selected, setSelected] = useState(initialReport)
  const [sourceId, setSourceId] = useState<string | null>(null)

  const boundCtx = useOwnerContext(ctx, owner)

  const [report, setReport] = useState<AnalysisReport | null>(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [revision, setRevision] = useState(0)
  const [logRequest, setLogRequest] = useState<{ runId: string } | null>(null)
  const [logError, setLogError] = useState('')
  const [log, setLog] = useState<{ run: unknown; events: unknown[]; errors: unknown[] } | null>(null)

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

  useEffect(() => {
    if (!isHistory || !logRequest) {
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
  }, [api, isHistory, logRequest])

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
          <nav aria-label={title+'页签'} className="flex flex-wrap gap-1">
            {tabs.map(([key,label])=>(
              <Button aria-pressed={tab===key} key={key} onClick={()=>setTab(key)} size="sm"
                variant={tab===key?'secondary':'ghost'}>{label}</Button>
            ))}
          </nav>
          <div className="flex gap-2">
            <AnalysisAction pending={pending} run={version => void act(async () => {
                await api(`/run/${stage}`, {version, request_id:crypto.randomUUID()})
                setSelected('')
              })} setup={setup}
              version={data?.version}/>
            <Button onClick={refresh} variant="ghost">
              刷新
            </Button>
          </div>
        </header>
        {error && (
          <p className="text-destructive" role="alert">
            {error}
          </p>
        )}
        {!data && !error && <p>正在读取分析数据…</p>}
        {data && (
          <>
            {setup && <p className="text-muted-foreground">{setup}。可在计划设置中检查「任务与账号权限」。</p>}
            <AnalysisSettings api={api} data={data} failed={setError} key={data.settings.version} saved={refresh} />
            {tab === 'business' ? (
              <BusinessDatasets api={api} ctx={boundCtx} data={data} saved={refresh} />
            ) : (
              <>
                {isHistory && (
                  <ReportVersionPicker loadedReport={report} onSelect={setSelected} reports={reports} selectedId={reportId} />
                )}
                {report ? (
                  <AnalysisResults
                    api={api}
                    heading={isHistory ? `${title}报告` : undefined}
                    key={`${report.id}:${tab}:${revision}`}
                    onSource={setSourceId}
                    report={report}
                    view={tab === 'market' ? 'market' : 'content'}
                  />
                ) : (
                  <p className="bg-muted/30 p-5 text-muted-foreground">
                    {setup ? '暂无历史报告' : '暂无报告，点「立即分析」生成第一份。'}
                  </p>
                )}
              </>
            )}
            {isHistory && (
              <section className="space-y-3 border-t pt-4">
                <h2 className="font-medium">执行过程与记录</h2>
                {data.runs
                  .filter(r => r.stage === stage)
                  .map(run => (
                    <details className="space-y-2" key={run.id}>
                      <summary className="cursor-pointer">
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
                      </summary>
                      <div className="flex gap-2">
                        <Button
                          onClick={() => {
                            if (logRequest?.runId !== run.id) {setLog(null)}
                            setLogError('')
                            setLogRequest({ runId: run.id })
                          }}
                          variant="outline"
                        >
                          读取完整过程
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
                      {logRequest?.runId === run.id && (
                        <>
                          {logError && <p role="alert">读取执行过程失败：{logError}</p>}
                          {!log && !logError && <p role="status">正在读取执行过程…</p>}
                          {log && (
                            <div className="space-y-2">
                              <div className="flex items-center gap-3">
                                <CopyButton label="复制完整过程" text={JSON.stringify(log, null, 2)} />
                                <span>复制完整过程</span>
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
                    </details>
                  ))}
              </section>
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
    return <Button onClick={() => host.navigate(scopedWritingLink('/operator?view=settings&planTab=operations'))}>去计划设置</Button>
  }
  return (
    <Button disabled={pending || version === undefined} onClick={() => version !== undefined && run(version)}>
      {pending ? '正在分析…' : '立即分析'}
    </Button>
  )
}
