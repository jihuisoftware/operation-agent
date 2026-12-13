import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { Problem } from './simple-problem'
import type { PlanView } from './daily-work'
import { BusinessByline } from './assistant-avatar'
import { TrialRecord, type TrialDraft } from './trial-record'
import { BusinessDirection, type Strategy } from './business-direction'
import { TaskList, PendingMessages, type BusinessCard } from './operator-tasks'

import { ExperienceEntry, type Experience } from './experience-entry'

import { PlatformCandidates, type Candidate } from './platform-candidates'

import { Objectives, type Direction } from './objectives'
interface Overview extends BusinessCard {
  objectives?: Direction
  snapshot_version?: string
  strategy?: Strategy
  gaps?: { id: string; question: string; category: string; day: string }[]
  weekly?: {
    id: string
    day: string
    topic: string
    judgment: string
    next_action: string
    reconsider_if: string
    evidence: { name: string; value: number; unit?: string }[]
  }[]
  browse: boolean
  active: boolean
  epoch: number
  experiences: Experience[]
  candidates: Candidate[]
  stops: { unscheduled: number; cancelled: number }[]
  drafts: TrialDraft[]
}
function WeeklySummary({ data }: { data: Overview }) {
  return (
    <>
      {!!data.weekly?.length && (
        <section className="space-y-2">
          <h2 className="font-medium">每周经营判断</h2>
          {data.weekly.map(week => (
            <article key={week.id}>
              <h3>
                {week.day} · {week.topic}
              </h3>
              <p>{week.judgment}</p>
              <p>下一步　{week.next_action}</p>
              <p>调整条件　{week.reconsider_if}</p>
              <p className="text-muted-foreground">
                依据　{week.evidence.map(e => e.name + ' ' + e.value + (e.unit || '')).join('、')}
              </p>
            </article>
          ))}
        </section>
      )}
    </>
  )
}

export function OperatorPage({
  ctx,
  tab = 'plan',
  record
}: {
  ctx: PluginContext
  tab?: PlanView
  record?: string | null
}) {
  const [data, setData] = useState<Overview>()
  const ready = Boolean(data)
  useEffect(() => {
    if (ready && tab === 'experience' && record)
      document.getElementById('experience-' + record)?.scrollIntoView?.({ block: 'center' })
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
    let live = true
    let loading = false
    let token = ''
    const refresh = async (background = false) => {
      if (loading || (background && (document.hidden || document.activeElement?.matches('input,textarea,select'))))
        return
      loading = true
      try {
        const path = day
          ? '/operator?day=' + encodeURIComponent(day)
          : token
            ? '/operator?since=' + encodeURIComponent(token)
            : '/operator'
        const value = await ctx.rest<Overview | { unchanged: true }>(path)
        if (!live || (background && document.activeElement?.matches('input,textarea,select'))) return
        setLoadError('')
        if ('unchanged' in value) return
        token = value.snapshot_version || ''
        setData(value)
      } catch (reason) {
        if (live) setLoadError(String(reason))
      } finally {
        loading = false
      }
    }
    void refresh()
    const wake = () => {
      if (!day && !document.hidden) void refresh(true)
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
    if (day === value) return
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
    try {
      await ctx.rest('/operator/' + path + '/' + row.id, {
        method: 'POST',
        body: {
          action,
          revision: row.revision,
          epoch: data?.epoch,
          target_topic: topic,
          ...fields
        }
      })
      setRevision(n => n + 1)
    } catch (reason) {
      setError(String(reason))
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
      setTopicOnly(false)
      setRevision(n => n + 1)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }
  const toggleBrowse = async () => {
    if (!data) return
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
  const readOnly = !data?.active || busy || Boolean(day || loadError)
  return (
    <main className="space-y-5 p-5">
      <header>
        <label>
          查看运营日期 <input disabled={busy} type="date" value={day} onChange={e => selectDate(e.target.value)} />
        </label>
        {day && (
          <Button disabled={busy} variant="link" onClick={() => selectDate('')}>
            返回今天
          </Button>
        )}
        <Button variant="link" onClick={() => setRevision(n => n + 1)}>
          刷新
        </Button>
      </header>
      {error && <Problem error={error} />}
      {loadError && <p role="alert">计划读取失败，请刷新后再操作。{loadError}</p>}
      {!data ? (
        !loadError && <p role="status">正在读取运营计划…</p>
      ) : (
        <>
          {!data.active && <p>业务已停止 · 最近停排 {data.stops.reduce((n, r) => n + r.unscheduled, 0)} 篇</p>}
          <div hidden={tab !== 'plan'}>
            <details className="space-y-3">
              <summary className="cursor-pointer text-sm text-muted-foreground">经营目标与每周复盘</summary>
              {!day && data.objectives && (
                <Objectives
                  ctx={ctx}
                  initial={data.objectives}
                  epoch={data.epoch}
                  disabled={readOnly}
                  refresh={() => setRevision(n => n + 1)}
                  key={data.epoch}
                />
              )}
              <BusinessDirection strategy={data.strategy} />
              <WeeklySummary data={data} />
            </details>
            <PendingMessages plan={data} />
            <fieldset id="today-tasks" disabled={readOnly} className="space-y-3">
              <legend>{day ? day + ' 运营计划' : '今日计划'}</legend>
              <BusinessByline ctx={ctx} businessId={data.business_id} />
              <label>
                <input type="checkbox" checked={data.browse} onChange={() => void toggleBrowse()} />{' '}
                随便逛逛（使用已有采集额度）
              </label>
              {!data.tasks.length && (
                <p>{day || !data.active ? '当天没有任务记录。' : '调度器将在运营时段生成可执行任务。'}</p>
              )}
              {data.briefing && (
                <p className="text-sm">
                  已完成 {data.briefing.finished} 项 · 待决定 {data.briefing.waiting} 项 · 需跟进 {data.briefing.issues}{' '}
                  项
                </p>
              )}
              <TaskList
                tasks={data.tasks}
                onChange={(task, action, instruction) =>
                  change('tasks', task, action, task.topic_id, instruction === undefined ? undefined : { instruction })
                }
              />
              {data.reports.map(report => (
                <details key={report.id + report.created}>
                  <summary>运营日结 · {new Date(report.created).toLocaleTimeString('zh-CN')}</summary>
                  <p className="whitespace-pre-wrap">{report.summary}</p>
                </details>
              ))}
            </fieldset>
          </div>
          <fieldset hidden={tab !== 'experience'} disabled={readOnly} className="space-y-3">
            <legend id="business-experiences">我的偏好与运营经验</legend>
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
            <label>
              类别{' '}
              <select value={category} onChange={e => setCategory(e.target.value)}>
                {['长期偏好', '行业知识', '受众反馈', '内容实验', '视觉风格', '平台特点'].map(value => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <label>
              经验或已核实的答复{' '}
              <input value={statement} maxLength={800} onChange={e => setStatement(e.target.value)} />
            </label>
            <label>
              允许自动回答的原问题（可选）{' '}
              <input value={question} maxLength={200} onChange={e => setQuestion(e.target.value)} />
            </label>
            <label>
              有效至（可选） <input type="date" value={validUntil} onChange={e => setValidUntil(e.target.value)} />
            </label>
            <label>
              <input type="checkbox" checked={topicOnly} onChange={e => setTopicOnly(e.target.checked)} />{' '}
              仅用于当前主题
            </label>
            <Button disabled={!statement.trim()} onClick={() => void add()}>
              {question.trim() ? '确认并授权此问答' : '保存业务经验'}
            </Button>
            {!data.experiences.length && <p>完成资料研读或指标复盘后，经验将出现在这里。</p>}
            {data.experiences.map(row => (
              <ExperienceEntry
                ctx={ctx}
                key={row.id + ':' + row.revision}
                row={row}
                change={(action, fields) => change('experiences', row, action, undefined, fields)}
              />
            ))}
          </fieldset>
          <fieldset hidden={tab !== 'platforms'} disabled={readOnly} className="space-y-3">
            <legend id="platform-discovery">平台候选与试运营</legend>
            <PlatformCandidates
              candidates={data.candidates}
              change={(row, action) => change('platforms', row, action)}
            />
            {data.drafts.map(row => (
              <TrialRecord
                key={row.id + ':' + row.revision}
                row={row}
                change={(action, fields) => change('trials', row, action, row.topic_id, fields)}
              />
            ))}
          </fieldset>
        </>
      )}
    </main>
  )
}
