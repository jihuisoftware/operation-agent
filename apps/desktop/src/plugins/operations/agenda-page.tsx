import { Button, Codicon, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { Forecast, Week } from './agenda-calendar'
import { type AgendaActions, RunEvent } from './agenda-events'
import { type Agenda, duration, planned, reason, rowsFor, statusText, taskTitle } from './agenda-model'
import { type PlanTask, TaskDetails, TaskRow } from './operator-tasks'
import { Problem } from './simple-problem'
import { recentRunsLink } from './workspace-navigation'
import { type OperationScope, scopePath } from './workspace-state'

interface Props {
  ctx: PluginContext
  scope?: OperationScope
  view: 'plan' | 'week' | 'history'
  select: (key: string) => void
}

function Counters({ data, actions }: { data: Agenda; actions: AgendaActions }) {
  const next = data.next_poll

  const cards = [
    [
      'edit',
      '新稿',
      data.drafts + ' 篇',
      data.modules.includes('content') ? '目标 ' + data.goal + ' 篇' : '未开启自动写稿',
      '/content?tab=drafts'
    ],
    ['send', '已发布', data.published + ' 篇', '每日上限 ' + data.publish_limit + ' 篇', '/content?tab=published'],
    [
      'comment-discussion',
      '主动评论',
      data.comments + ' 条',
      '每日上限 ' + data.comment_limit + ' 条',
      '/interactions?tab=comment'
    ],
    [
      'bell',
      '下次查通知',
      next ? (next.startsWith(data.today) ? '' : '明天 ') + next.slice(11, 16) : '—',
      next ? '每 ' + duration(data.interval) : '暂无安排',
      '/interactions?tab=messages'
    ]
  ]

  return (
    <div className="grid grid-cols-2 gap-3 @[38rem]:grid-cols-4">
      {cards.map(([icon, label, value, hint, path]) => (
        <button
          className="space-y-1.5 rounded-xl border border-(--ui-stroke-tertiary) p-3 text-left transition-colors hover:border-primary/40 hover:bg-primary/5 @lg:p-4"
          key={label}
          onClick={() => actions.go(path)}
          type="button"
        >
          <span className="flex items-center gap-2 text-xs text-(--ui-text-secondary)">
            <Codicon className="text-primary" name={icon} />
            {label}
          </span>
          <span className="block text-xl font-semibold tabular-nums">{value}</span>
          <span className="block text-xs text-muted-foreground">{hint}</span>
        </button>
      ))}
    </div>
  )
}

interface DayProps {
  data: Agenda
  day: string
  actions: AgendaActions
  history: boolean
  week: boolean
}

function Timeline({ data, day, actions, history, week }: DayProps) {
  const [issuesOnly, setIssuesOnly] = useState(false)
  const { untimed, timed: all } = rowsFor(data, day, history || day !== data.today ? [] : data.tasks, history)

  const timed =
    history && issuesOnly
      ? all.filter(
          row =>
            'run' in row &&
            (['paused', 'failed', 'interrupted', 'needs_attention'].includes(row.run.state) ||
              row.run.receipts.some(r => r.partial || r.error || r.code))
        )
      : all

  const pending = untimed.filter(t => t.status === 'manual' || t.status === 'review')
  const others = untimed.filter(t => !pending.includes(t))

  const taskRow = (task: PlanTask) => (
    <TaskRow
      disabled={actions.busy || !planned(data, day)}
      key={task.id}
      onChange={async (t, action, instruction) =>
        actions.post(
          '/operator/tasks/' + t.id,
          { action, revision: t.revision, epoch: data.epoch, target_topic: t.topic_id, instruction },
          '任务已更新。'
        )
      }
      task={{ ...task, label: taskTitle(task.stage || '', task.label), detail: reason(task.detail || '') }}
    />
  )

  return (
    <>
      {!!pending.length && (
        <section className="rounded-xl border border-primary/20 bg-primary/5 px-4 pt-3">
          <h2 className="font-semibold">等你确认 · {pending.length}</h2>
          {pending.map(taskRow)}
        </section>
      )}
      {week && day >= data.today && !history && <Forecast data={data} day={day} />}
      {!!others.length && <section className="divide-y divide-(--ui-stroke-tertiary)">{others.map(taskRow)}</section>}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold">
          {day === data.today ? '今天 · ' + day.slice(5) : day}
          {history && (
            <Button
              aria-pressed={issuesOnly}
              className="ml-3"
              onClick={() => setIssuesOnly(v => !v)}
              size="sm"
              variant={issuesOnly ? 'secondary' : 'ghost'}
            >
              只看异常
            </Button>
          )}
        </h2>
        {!timed.length && (
          <div className="rounded-xl bg-muted/30 px-3 py-8 text-center text-sm text-muted-foreground">
            {issuesOnly ? '当天没有异常记录。' : day > data.today ? '这天还没有定时发布的稿件。' : '当天暂无执行记录。'}
          </div>
        )}
        <ol className="divide-y divide-(--ui-stroke-tertiary)">
          {timed.map(row => (
            <li
              className="grid grid-cols-[3.75rem_minmax(0,1fr)] gap-2 py-4 @lg:grid-cols-[5rem_minmax(0,1fr)]"
              key={row.id}
            >
              <time className="pt-0.5 text-sm font-medium tabular-nums text-(--ui-text-secondary)">{row.time}</time>
              {'run' in row ? (
                <RunEvent actions={actions} data={data} history={history} run={row.run}>
                  {row.task &&
                    (row.task.can_undo ? (
                      taskRow(row.task)
                    ) : (
                      <TaskDetails expanded task={{ ...row.task, detail: undefined }} />
                    ))}
                </RunEvent>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-primary/10 px-2 py-1 text-xs text-primary">排期发布</span>
                  <span className="mr-auto text-sm">{row.release.title}</span>
                  <Button
                    onClick={() => actions.go('/content?tab=pending&record=' + encodeURIComponent(row.id))}
                    size="sm"
                    variant="outline"
                  >
                    查看排期
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}

function useAgenda({ ctx, scope, view }: Props, offset: number, revision: number) {
  const [data, setData] = useState<Agenda>()

  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    let loading = false

    async function read() {
      if (loading) {
        return
      }

      loading = true

      try {
        const value = await ctx.rest<Agenda>('/operator/agenda?offset=' + offset)

        if (live) {
          setData(value)
          setError('')
        }
      } catch (e) {
        if (live) {
          setError(String(e))
        }
      } finally {
        loading = false
      }
    }

    void read()

    const timer = window.setInterval(() => {
      if (!document.hidden) {
        void read()
      }
    }, 60000)

    return () => {
      live = false
      window.clearInterval(timer)
    }
  }, [ctx, scope?.topic_id, scope?.business_id, view, offset, revision])

  return { data, error }
}

export function AgendaPage(props: Props) {
  const [offset, shift] = useState(0)

  return (
    <AgendaBody
      {...props}
      key={[props.scope?.business_id, props.scope?.topic_id, props.view, offset].join(':')}
      offset={offset}
      shift={shift}
    />
  )
}

function AgendaBody(props: Props & { offset: number; shift: (n: number) => void }) {
  const { ctx, scope, offset, shift, view, select } = props
  const [revision, refresh] = useState(0)
  const [day, choose] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failure, fail] = useState('')
  const { data, error } = useAgenda(props, offset, revision)
  const history = view === 'history'

  if (!data) {
    return (
      <div className="p-5 text-sm">
        {error ? (
          <>
            <Problem error={error} />
            <Button onClick={() => refresh(n => n + 1)}>重新加载</Button>
          </>
        ) : (
          <p role="status">正在读取日程…</p>
        )}
      </div>
    )
  }

  const selected = (data.days.includes(day) && day) || (offset === 0 ? data.today : data.days[0])

  const actions: AgendaActions = {
    go: path => host.navigate(scope ? scopePath(path, scope) : path),
    record: id => host.navigate(recentRunsLink(scope, id)),
    busy: busy || !!error,
    post: async (path, body, success) => {
      if (busy || error) {
        return
      }

      setBusy(true)
      fail('')
      setNotice('')

      try {
        const result = await ctx.rest<{ detail?: string; warning?: string }>(path, {
          method: 'POST',
          body,
          timeoutMs: 1800000
        })

        const raw = result?.warning || result?.detail
        setNotice(raw ? reason(raw) || '请查看执行详情确认结果。' : success)
      } catch (e) {
        fail(String(e))
      } finally {
        setBusy(false)
        refresh(n => n + 1)
      }
    }
  }

  return (
    <main className="min-w-0 space-y-5 p-5 text-sm">
      <AgendaHeader actions={actions} data={data} refresh={() => refresh(n => n + 1)} scope={scope} view={view} />
      {error && <Problem error={error} />}
      {failure && <Problem error={failure} />}
      {(notice || busy) && <p role="status">{busy ? '正在处理…' : notice}</p>}
      {view === 'plan' ? (
        <>
          <Counters actions={actions} data={data} />
          <div className="flex flex-wrap items-center justify-between gap-1 text-xs text-(--ui-text-secondary)">
            <span>
              {planned(data, data.today)
                ? '工作时段 ' + data.window.join(' – ')
                : data.replaced
                  ? '今天已改为单独运行'
                  : '今天没有自动安排'}
            </span>
            <Button onClick={() => select('progress')} size="sm" variant="link">
              查看写稿进度与运行条件 <Codicon name="arrow-right" />
            </Button>
          </div>
          {!!data.waiting && (
            <Button onClick={() => actions.go('/content?tab=pending')} variant="link">
              {data.waiting} 篇稿件等待安排发布时间
            </Button>
          )}
        </>
      ) : (
        <Week data={data} history={history} offset={offset} select={choose} selected={selected} shift={shift} />
      )}
      <Timeline actions={actions} data={data} day={selected} history={history} week={view === 'week'} />
    </main>
  )
}

interface HeaderProps {
  actions: AgendaActions
  data: Agenda
  refresh: () => void
  scope?: OperationScope
  view: Props['view']
}

function AgendaHeader({ actions, data, refresh, scope, view }: HeaderProps) {
  const controllable =
    data.configured && !data.archived && !data.business_paused && (!data.deadline || data.today <= data.deadline)

  return (
    <header className="flex flex-wrap items-center gap-2">
      <h2 className="font-semibold">{data.topic || '当前主题'}</h2>
      <span
        className={
          'rounded-full bg-current/5 px-2 py-1 text-xs ' +
          (planned(data, data.today) ? 'text-(--ui-green)' : 'text-muted-foreground')
        }
      >
        {statusText(data)}
      </span>
      <span className="mr-auto text-xs text-muted-foreground">
        {data.timezone === 'Asia/Shanghai' ? '北京时间' : data.timezone}
      </span>
      {view === 'plan' && controllable && (
        <Button
          disabled={actions.busy}
          onClick={() =>
            actions.post(
              '/plan/control',
              { version: data.version, action: data.enabled ? 'pause' : 'resume' },
              data.enabled ? '计划已暂停。' : '计划已恢复。'
            )
          }
          size="sm"
          variant="outline"
        >
          <Codicon name={data.enabled ? 'debug-pause' : 'play'} />
          {data.enabled ? '暂停计划' : '恢复计划'}
        </Button>
      )}
      {view === 'history' && (
        <Button onClick={() => host.navigate(recentRunsLink(scope))} size="sm" variant="outline">
          查看详细记录
        </Button>
      )}
      <Button aria-label="刷新日程" onClick={refresh} size="sm" variant="ghost">
        <Codicon name="refresh" />
      </Button>
    </header>
  )
}
