import { Button, Checkbox, Codicon, Input, type PluginContext, Textarea, useI18n } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { BusinessDirection, type Strategy } from './business-direction'
import type { PlanView } from './daily-work'
import { type Experience, ExperienceEntry } from './experience-entry'
import { type Direction, Objectives } from './objectives'
import { type BusinessCard, PendingMessages, TaskList } from './operator-tasks'
import { PlanningLimits, type TopicLimits } from './planning-limits'
import { type Candidate, PlatformCandidates, usePlatformText } from './platform-candidates'
import { Problem, readableError } from './simple-problem'
import { reportPublication } from './trial-publication'
import { type TrialDraft, TrialRecord } from './trial-record'
import { type WeeklyDecision, WeeklySummary } from './weekly-decisions'
import {
  type ClosedReview,
  MeasurementHistory,
  type MeasurementReview,
  WeeklyMeasurements
} from './weekly-measurements'
interface Overview extends BusinessCard {
  measurement_reviews?: MeasurementReview[]
  measurement_history?: ClosedReview[]
  planning_limits?: TopicLimits[]
  objectives?: Direction
  snapshot_version?: string
  strategy?: Strategy
  gaps?: { id: string; question: string; category: string; day: string }[]
  weekly?: WeeklyDecision[]
  browse: boolean
  active: boolean
  epoch: number
  experiences: Experience[]
  candidates: Candidate[]
  stops: { unscheduled: number; cancelled: number }[]
  drafts: TrialDraft[]
}

interface DateControlProps {
  busy: boolean
  day: string
  selectDate: (day: string) => void
}

interface PlanToolbarProps extends DateControlProps {
  tab: PlanView
  refresh: () => void
  plan?: Overview
}

function PlanToolbar({ busy, day, selectDate, tab, refresh, plan }: PlanToolbarProps) {
  const research = usePlatformText()
  const { t } = useI18n()

  return tab === 'platforms' ? (
    <header className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold" id="platform-discovery">
        {research('title')}
      </h2>
      <Button onClick={refresh} size="sm" variant="ghost">
        <Codicon name="refresh" />
        {t.common.refresh}
      </Button>
      {day && (
        <div className="flex w-full flex-wrap items-center gap-2 text-xs text-muted-foreground">
          {research('historical')}
          <Button disabled={busy} onClick={() => selectDate('')} size="inline" variant="link">
            {research('allDays')}
          </Button>
        </div>
      )}
    </header>
  ) : (
    <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <h2 className="flex items-center gap-2 text-sm font-medium text-(--ui-text-secondary)">
        <Codicon name={tab === 'plan' ? 'organization' : 'bulb'} />
        {tab === 'plan'
          ? day
            ? '历史记录 · 只读'
            : '本业务的全部主题'
          : tab === 'reports'
            ? '本业务的全部主题'
            : tab === 'options'
              ? '本业务的全部主题'
              : '我的运营经验'}
      </h2>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {day && (
          <Button disabled={busy} onClick={() => selectDate('')} size="sm" variant="link">
            返回今天
          </Button>
        )}
        <label className="relative inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-muted/60 px-3 py-1.5 text-xs font-medium focus-within:ring-2 focus-within:ring-primary">
          <Codicon name="calendar" />
          {day || plan?.day || '选择日期'}
          <Codicon name="chevron-down" />
          <input
            aria-label="查看运营日期"
            className="absolute inset-0 size-full cursor-pointer opacity-0"
            disabled={busy}
            onChange={e => selectDate(e.target.value)}
            onClick={e => e.currentTarget.showPicker?.()}
            type="date"
            value={day || plan?.day || ''}
          />
        </label>
        <Button onClick={refresh} size="sm" variant="ghost">
          <Codicon name="refresh" />
          刷新
        </Button>
      </div>
    </header>
  )
}

interface PlatformDraftsProps extends DateControlProps {
  drafts: TrialDraft[]
  readOnly: boolean
  change: (row: TrialDraft, action: string, fields: Record<string, string>) => Promise<void>
}

function PlatformDrafts({ busy, day, selectDate, drafts, readOnly, change }: PlatformDraftsProps) {
  const research = usePlatformText()

  if (!drafts.length && !day) {
    return null
  }

  return (
    <section className="space-y-3">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">{research('drafts')}</h2>
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          {research('draftDay')}
          <input disabled={busy} onChange={e => selectDate(e.target.value)} type="date" value={day} />
        </label>
      </header>
      {!drafts.length && <p className="text-sm text-muted-foreground">{research('noDrafts')}</p>}
      <fieldset className="min-w-0 space-y-3" disabled={readOnly}>
        {drafts.map(row => (
          <TrialRecord
            change={(action, fields) => change(row, action, fields)}
            key={row.id + ':' + row.revision}
            row={row}
          />
        ))}
      </fieldset>
    </section>
  )
}

function BrowseControl({
  enabled,
  readOnly,
  toggle
}: {
  enabled: boolean
  readOnly: boolean
  toggle: () => Promise<void>
}) {
  return (
    <details className="space-y-3 text-sm">
      <summary className="cursor-pointer text-muted-foreground">额外采集 · {enabled ? '已开启' : '已关闭'}</summary>
      <label className="flex w-fit items-center gap-2 text-xs text-muted-foreground">
        <Checkbox checked={enabled} disabled={readOnly} onCheckedChange={() => void toggle()} />
        允许助手主动浏览公开内容，占用采集额度
      </label>
    </details>
  )
}

function formState(feedback: boolean, data?: Overview) {
  return { open: feedback || data?.experiences.length === 0, key: feedback ? 'feedback' : 'new' }
}

function NoTasks({ plan, day, setup }: { plan: Overview; day: string; setup?: () => void }) {
  if (plan.tasks.length) {
    return null
  }

  const scheduled = !day && plan.active

  return (
    <div className="grid justify-items-center gap-2 rounded-xl bg-muted/40 px-4 py-10 text-center">
      <Codicon className="text-primary" name="calendar" size={26} />
      <p className="font-medium">{scheduled ? '今天还没有任务' : '当天没有任务记录。'}</p>
      {scheduled && setup && (
        <Button onClick={setup} variant="outline">
          查看计划设置
        </Button>
      )}
    </div>
  )
}

export function OperatorPage({
  ctx,
  tab = 'plan',
  onSetup,
  topicFeedback = false,
  record
}: {
  ctx: PluginContext
  tab?: PlanView
  onSetup?: () => void
  topicFeedback?: boolean
  record?: string | null
}) {
  const research = usePlatformText()
  const [data, setData] = useState<Overview>()
  const ready = Boolean(data)
  useEffect(() => {
    if (ready && tab === 'experience' && record) {
      document.getElementById('experience-' + record)?.scrollIntoView?.({ block: 'center' })
    }
  }, [ready, tab, record])
  const [day, setDay] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [statement, setStatement] = useState('')
  const [question, setQuestion] = useState('')
  const [category, setCategory] = useState('长期偏好')
  const [revision, setRevision] = useState(0)
  const [validUntil, setValidUntil] = useState('')
  const [topicOnly, setTopicOnly] = useState(false)
  const [loadError, setLoadError] = useState('')
  useEffect(() => {
    if (topicFeedback && !statement && !question) {
      setCategory('受众反馈')
      setTopicOnly(true)
    }
  }, [topicFeedback, statement, question])
  useEffect(() => {
    let live = true
    let loading = false
    let token = ''

    const refresh = async (background = false) => {
      if (loading || (background && (document.hidden || document.activeElement?.matches('input,textarea,select')))) {
        return
      }

      loading = true

      try {
        const path = day
          ? '/operator?day=' + encodeURIComponent(day)
          : token
            ? '/operator?since=' + encodeURIComponent(token)
            : '/operator'

        const value = await ctx.rest<Overview | { unchanged: true }>(path)

        if (!live || (background && document.activeElement?.matches('input,textarea,select'))) {
          return
        }

        setLoadError('')

        if ('unchanged' in value) {
          return
        }

        token = value.snapshot_version || ''
        setData(value)
      } catch (reason) {
        if (live) {
          setLoadError(String(reason))
        }
      } finally {
        loading = false
      }
    }

    void refresh()

    const wake = () => {
      if (!day && !document.hidden) {
        void refresh(true)
      }
    }

    document.addEventListener('visibilitychange', wake)
    const timer = day ? undefined : window.setInterval(() => void refresh(true), 30000)

    return () => {
      live = false
      document.removeEventListener('visibilitychange', wake)
      window.clearInterval(timer)
    }
  }, [ctx, revision, day])

  const selectDate = (value: string) => {
    if (day === value) {
      return
    }

    setData(undefined)
    setDay(value)
    setError('')
    setLoadError('')
  }

  const change = async (
    path: string,
    row: { id: string; revision: number },
    action: string,
    topic?: string,
    fields?: Record<string, string>
  ) => {
    setBusy(true)
    setError('')

    const reporting = path === 'trials' && (action === 'report' || action === 'sample' || action === 'correct_sample')

    try {
      if (reporting) {
        await reportPublication(ctx, row.id, row.revision, data?.epoch, topic, fields, action)
      } else {
        await ctx.rest('/operator/' + path + '/' + row.id, {
          method: 'POST',
          body: { action, revision: row.revision, epoch: data?.epoch, target_topic: topic, ...fields }
        })
      }

      setRevision(n => n + 1)
    } catch (reason) {
      setError(String(reason))

      if (reporting || action === 'application') { setRevision(n => n + 1) }
    } finally {
      setBusy(false)
    }
  }

  const add = async () => {
    setBusy(true)
    setError('')

    try {
      await ctx.rest('/operator/experiences', {
        method: 'POST',
        body: { epoch: data?.epoch, category, statement, question, valid_until: validUntil, topic_only: topicOnly }
      })
      setStatement('')
      setQuestion('')
      setValidUntil('')
      setTopicOnly(topicFeedback)
      setRevision(n => n + 1)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  const toggleBrowse = async () => {
    if (!data) {
      return
    }

    setBusy(true)
    setError('')

    try {
      await ctx.rest('/operator/browse', { method: 'POST', body: { enabled: !data.browse, epoch: data.epoch } })
      setRevision(n => n + 1)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  const readOnly = isReadOnly(data, busy, day, loadError)
  const experienceForm = formState(topicFeedback, data)

  return (
    <main className="@container min-w-0 space-y-4 p-5 text-sm">
      {tab !== 'options' && (
        <PlanToolbar
          busy={busy}
          day={day}
          plan={data}
          refresh={() => setRevision(n => n + 1)}
          selectDate={selectDate}
          tab={tab}
        />
      )}
      {error && <Problem error={error} />}
      {loadError && <p role="alert">计划读取失败，请刷新后再操作。{readableError(loadError)}</p>}
      {!data ? (
        !loadError && <p role="status">正在读取运营计划…</p>
      ) : (
        <>
          {!data.active && <p>业务已停止 · 最近停排 {data.stops.reduce((n, r) => n + r.unscheduled, 0)} 篇</p>}
          {tab === 'plan' && (
            <div className="space-y-5" id="today-tasks">
              <NoTasks day={day} plan={data} setup={onSetup} />
              <TaskList
                disabled={readOnly}
                history={!!day || !data.active}
                onChange={(task, action, instruction) =>
                  change('tasks', task, action, task.topic_id, instruction === undefined ? undefined : { instruction })
                }
                overview
                tasks={data.tasks}
              />

              <PendingMessages plan={data} />
            </div>
          )}
          {tab === 'options' && (
            <div className="space-y-4">
              <h3 className="font-medium">本业务的全部主题</h3>
              <PlanningLimits day={day} topics={data.planning_limits} />
              {!day && <BrowseControl enabled={data.browse} readOnly={readOnly} toggle={toggleBrowse} />}
              {data.objectives && (
                <Objectives
                  ctx={ctx}
                  disabled={readOnly}
                  epoch={data.epoch}
                  initial={data.objectives}
                  key={data.epoch}
                  refresh={() => setRevision(n => n + 1)}
                />
              )}
            </div>
          )}
          {tab === 'reports' && (
            <div className="space-y-4">
              <WeeklyMeasurements
                ctx={ctx}
                day={day}
                loadError={loadError}
                plan={data}
                refresh={() => setRevision(n => n + 1)}
              />
              <section aria-label="各主题复盘" className="space-y-4">
                <MeasurementHistory
                  ctx={ctx}
                  day={day}
                  loadError={loadError}
                  plan={data}
                  refresh={() => setRevision(n => n + 1)}
                />
                <BusinessDirection strategy={data.strategy} />
                <WeeklySummary ctx={ctx} data={data} readOnly={readOnly} refresh={() => setRevision(n => n + 1)} />
              <ReviewEmpty data={data} day={day} />
              </section>
            </div>
          )}
          {tab === 'experience' && (
            <fieldset className="min-w-0 space-y-4" disabled={readOnly}>
              <legend className="sr-only" id="business-experiences">
                我的偏好与运营经验
              </legend>
              {topicFeedback && <p className="text-sm text-muted-foreground">记下读者的反馈，供下次选题和写稿参考。</p>}
              {!!data.gaps?.length && (
                <details>
                  <summary>待研究的问题 · {data.gaps.length}</summary>
                  {data.gaps.map(row => (
                    <p key={row.id}>
                      {row.day} · {row.category} · {row.question}
                    </p>
                  ))}
                </details>
              )}
              {!day && (
                <details
                  className="space-y-3 rounded-lg bg-muted/40 p-4"
                  key={experienceForm.key}
                  open={experienceForm.open}
                >
                  <summary className="cursor-pointer font-medium text-primary">记录一条经验</summary>
                  <div className="grid items-end gap-3 @lg:grid-cols-2">
                    <label className="grid gap-1.5">
                      类别
                      <select
                        className="rounded border bg-background p-2"
                        onChange={e => setCategory(e.target.value)}
                        value={category}
                      >
                        {['长期偏好', '行业知识', '受众反馈', '内容实验', '视觉风格', '平台特点'].map(value => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </label>
                    <label className="grid gap-1.5">
                      有效至（可选）
                      <Input onChange={e => setValidUntil(e.target.value)} type="date" value={validUntil} />
                    </label>
                  </div>
                  <label className="grid gap-1.5">
                    经验或已核实的答复
                    <Textarea
                      maxLength={800}
                      onChange={e => setStatement(e.target.value)}
                      placeholder="什么做法有效？下次想试试什么？"
                      rows={2}
                      value={statement}
                    />
                  </label>
                  <label className="grid gap-1.5">
                    允许自动回答的原问题（可选）
                    <Input maxLength={200} onChange={e => setQuestion(e.target.value)} value={question} />
                  </label>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label className="flex items-center gap-2">
                      <Checkbox checked={topicOnly} onCheckedChange={v => setTopicOnly(v === true)} />
                      仅用于当前主题
                    </label>
                    <Button disabled={!statement.trim()} onClick={() => void add()}>
                      {question.trim() ? '确认并授权此问答' : '保存业务经验'}
                    </Button>
                  </div>
                </details>
              )}
              {!data.experiences.length && <p className="text-muted-foreground">还没有运营经验</p>}
              {data.experiences.map(row => (
                <ExperienceEntry
                  change={(action, fields) => change('experiences', row, action, undefined, fields)}
                  changeApplication={(work, fields) => change('trials', work, 'application', row.topic_id, fields)}
                  ctx={ctx}
                  key={row.id + ':' + row.revision}
                  row={row}
                />
              ))}
            </fieldset>
          )}
          {tab === 'platforms' && (
            <section aria-label={research('title')} className="min-w-0 space-y-6">
              <PlatformCandidates
                candidates={data.candidates}
                change={(row, action) => change('platforms', row, action)}
                disabled={readOnly}
              />
              <PlatformDrafts
                busy={busy}
                change={(row, action, fields) => change('trials', row, action, row.topic_id, fields)}
                day={day}
                drafts={data.drafts}
                readOnly={readOnly}
                selectDate={selectDate}
              />
            </section>
          )}
        </>
      )}
    </main>
  )
}

function isReadOnly(data: Overview | undefined, busy: boolean, day: string, loadError: string) {
  return !data?.active || busy || Boolean(day || loadError)
}

function ReviewEmpty({data,day}:{data:Overview;day:string}){
  const current = !day && data.active && data.objectives?.review_metric && data.measurement_reviews?.some(group=>group.revision===data.objectives?.revision)

  if(current || data.measurement_history?.length || data.weekly?.length || data.strategy?.topics?.length){return null}

  return <p className="rounded-lg bg-muted/30 px-4 py-8 text-center text-muted-foreground">这周还没有复盘记录</p>
}
