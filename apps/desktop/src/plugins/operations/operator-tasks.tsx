import { Badge, Button, Codicon, ConfirmDialog, formatTimestamp, formatTimestampMinute, host } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { reason } from './agenda-model'
import { recentRunsLink } from './workspace-navigation'
import { scopePath } from './workspace-state'

interface Alternative {
  score: number
  instruction: string
  reason: string
  factors: number[]
  basis?: string[]
  default_estimates?: boolean
  default_review?: boolean
  counter_basis?: string[]
  review_on?: string
  reconsider_if?: string
}

interface PlanChange {
  alternatives?: Alternative[]
  revision?: number
  reverted_revision?: number
  goal?: string
  counter_basis?: string[]
  review_on?: string
  reconsider_if?: string
  at: string
  actor: 'operator' | 'agent'
  action?: string
  reason?: string
  previous_instruction?: string
  previous_reason?: string
  instruction?: string
  state: string
  basis?: string[]
}

export interface PlanTask {
  run_id?: string
  stage?: string
  id: string
  topic: string
  topic_id: string
  label: string
  status: string
  revision: number
  can_undo?: boolean
  decision_revision?: number
  objectives?: { revision: number; week?: string; month?: string; quarter?: string }
  expected_output: string
  window: string[]
  platform: string
  account: string
  instruction: string
  reason: string
  detail?: string
  proposed_skip?: boolean
  priority?: 'first' | 'normal' | 'later'
  question?: string
  basis?: string[]
  changes?: PlanChange[]
  owner?: string
  deadline?: string
  authorization?: string
  publish_at?: string
  business_id: string
  experience_refs?: { id: string; revision: number }[]
  references?: { title: string; section: number; id: string }[]
  manuscripts?: {
    id: string
    title: string
    tab: string
    revision: number
    action_id?: string
    account?: string
    publish_at?: string
    detail?: string
    reviewer?: string
  }[]
}

export interface BusinessCard {
  topic_id?: string
  plan_id?: string
  day?: string
  shared_at?: string
  followups?: { id: string; business_id: string; topic_id: string; topic: string; status: string; detail: string }[]
  briefing?: { finished: number; waiting: number; issues: number; reports: number }
  business_id: string
  tasks: PlanTask[]
  reports: { id: string; created: string; summary: string; topic_id: string; topic: string }[]
}

const states: Record<string, string> = {
  manual: '人工跟进',
  handled: '已办结',
  expired: '已过期',
  ready: '待执行',
  review: '待决定',
  skipped: '已跳过',
  running: '执行中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已撤销',
  interrupted: '已停止',
  needs_attention: '需核对',
  superseded: '已替换',
  paused: '已暂停'
}

const decisions: Record<string, string> = {
  undo: '撤销调整，恢复原计划',
  take: '人工接手',
  finish: '办结',
  edit: '修改要求',
  approve: '批准执行',
  skip: '跳过',
  hold: '转为待审',
  trial: '今天试一次',
  cancel_trial: '撤回试验，恢复原任务说明'
}

function DecisionContext({ entry }: { entry: PlanChange }) {
  if (!entry.review_on) {
    return null
  }

  return (
    <div className="space-y-1 text-sm">
      {entry.goal && <p>调整目标 · {entry.goal}</p>}
      {entry.counter_basis?.length ? (
        entry.counter_basis.map((item, index) => <p key={index}>相反依据 · {item}</p>)
      ) : (
        <p className="text-muted-foreground">本次建议未引用相反依据</p>
      )}
      <p>
        建议复查日 · {entry.review_on}
        {entry.alternatives?.[0]?.default_review && '（默认一周后）'}
      </p>
      {entry.reconsider_if && <p>重新考虑的条件 · {entry.reconsider_if}</p>}
      {entry.alternatives?.[0] && (
        <p className="text-muted-foreground">
          相对估计（1–5 分） · 成本 {entry.alternatives[0].factors[2]} · 风险 {entry.alternatives[0].factors[3]}
          {entry.alternatives[0].default_estimates && ' · 部分评分使用默认值'}
        </p>
      )}
    </div>
  )
}

function AlternativeBasis({ option }: { option: Alternative }) {
  return (
    <>
      <p>{option.reason}</p>
      {option.basis?.map((label, i) => (
        <p key={i}>备选依据 · {label}</p>
      ))}
      {option.counter_basis?.map((label, i) => (
        <p key={i}>备选相反依据 · {label}</p>
      ))}
      {option.review_on && <p>建议复查日 · {option.review_on}</p>}
      {option.reconsider_if && <p>重新考虑的条件 · {option.reconsider_if}</p>}
    </>
  )
}

function TaskHistory({ changes, current }: { changes: PlanChange[]; current?: number }) {
  if (!changes.length) {
    return null
  }

  const decision = current && changes.find(entry => entry.actor === 'agent' && entry.revision === current)

  return (
    <>
      {decision && <DecisionContext entry={decision} />}
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">调整记录（{changes.length}）</summary>
        <ol className="space-y-2 py-1">
          {changes.map(entry => (
            <li key={entry.at}>
              <p>
                {formatTimestamp(entry.at)} ·{' '}
                {entry.actor === 'agent'
                  ? 'Agent 调整'
                  : entry.action === 'approve' && entry.state === 'skipped'
                    ? '批准跳过'
                    : decisions[entry.action || ''] || '人工调整'}{' '}
                · {states[entry.state] || entry.state}
              </p>
              {entry !== decision && <DecisionContext entry={entry} />}
              {entry.previous_reason && <p>原计划&emsp;{entry.previous_reason}</p>}
              {entry.previous_instruction && entry.previous_instruction !== entry.instruction && (
                <p>原要求&emsp;{entry.previous_instruction}</p>
              )}
              {entry.instruction && <p>新要求&emsp;{entry.instruction}</p>}
              {entry.reason && <p>{entry.reason}</p>}
              {entry.alternatives?.map((option, index) => (
                <div className="border-l pl-2" key={index}>
                  <p>
                    {index === 0 ? '选中方案' : '备选方案'} · 综合分 {option.score} · {option.instruction}
                  </p>
                  <p>
                    预计收益 {option.factors[0]} · 紧迫度 {option.factors[1]} · 成本 {option.factors[2]} · 风险{' '}
                    {option.factors[3]} · 预计把握 {option.factors[4]}%
                  </p>
                  {index > 0 && <AlternativeBasis option={option} />}
                </div>
              ))}
              {entry.basis?.map((item, index) => (
                <p className="text-muted-foreground" key={index}>
                  {item}
                </p>
              ))}
            </li>
          ))}
        </ol>
      </details>
    </>
  )
}

interface TaskProps {
  task: PlanTask
  onChange: (task: PlanTask, action: string, instruction?: string) => Promise<void>
}

function UndoAdjustment({ task, onChange, disabled }: TaskProps & { disabled?: boolean }) {
  const [open, setOpen] = useState(false)
  const prior = task.changes?.[0]

  if (!task.can_undo || prior?.actor !== 'agent' || prior.revision !== task.revision) {
    return null
  }

  return (
    <>
      <Button disabled={disabled} onClick={() => setOpen(true)} variant="outline">
        撤销本次调整
      </Button>
      {open && (
        <ConfirmDialog
          confirmLabel="恢复原计划"
          description={`${task.topic} · ${task.label}\n恢复后 · ${prior.previous_instruction || prior.previous_reason || '沿用原计划'}\n任务将恢复为待执行。本轮不再自动调整这项任务。`}
          dismissOnConfirm
          onClose={() => setOpen(false)}
          onConfirm={() => onChange(task, 'undo')}
          open
          title="撤销最近一次智能体调整？"
        />
      )}
    </>
  )
}

function TaskControls({ task, onChange }: TaskProps) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState<{ text: string; revision: number }>()

  const stale =
    draft !== undefined && draft.revision !== task.revision && draft.text !== task.instruction ? draft : undefined

  const editing = draft !== undefined && draft.text !== task.instruction
  const waiting = task.status === 'review'

  return (
    <>
      <div className="mb-2 space-y-2" hidden={!open}>
        <label className="block text-sm">
          本次任务要求
          <textarea
            className="mt-1 block w-full rounded border bg-transparent p-2 text-sm"
            maxLength={800}
            onChange={event =>
              setDraft({ text: event.target.value, revision: editing && draft ? draft.revision : task.revision })
            }
            rows={2}
            value={draft?.text ?? task.instruction}
          />
        </label>
        {stale && (
          <div role="alert">
            <p>任务已更新。当前要求&emsp;{task.instruction || '沿用原计划'}</p>
            <Button onClick={() => setDraft({ text: stale.text, revision: task.revision })} variant="link">
              保留我的修改
            </Button>
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {editing && (
          <Button
            disabled={!editing || Boolean(stale)}
            onClick={() => void onChange(task, 'edit', draft?.text)}
            size="sm"
            variant="outline"
          >
            保存本次要求
          </Button>
        )}
        {waiting && (
          <Button disabled={editing} onClick={() => void onChange(task, 'approve')} size="sm">
            {task.proposed_skip ? '批准跳过' : '批准执行'}
          </Button>
        )}
        <Button
          aria-expanded={open}
          disabled={editing}
          onClick={() => {
            setDraft(undefined)
            setOpen(!open)
          }}
          size="sm"
          variant="outline"
        >
          {open ? '收起调整' : '调整任务'}
        </Button>
        {open && (
          <>
            {!waiting && (
              <Button disabled={editing} onClick={() => void onChange(task, 'hold')} size="sm" variant="outline">
                改为人工确认
              </Button>
            )}
            <Button disabled={editing} onClick={() => void onChange(task, 'skip')} variant="ghost">
              跳过
            </Button>
            <Button disabled={editing} onClick={() => void onChange(task, 'take')} variant="ghost">
              人工接手
            </Button>
          </>
        )}
        <UndoAdjustment disabled={editing} key={task.revision} onChange={onChange} task={task} />
        {editing && (
          <Button
            onClick={() => {
              setDraft(undefined)
              setOpen(false)
            }}
            variant="link"
          >
            放弃修改
          </Button>
        )}
      </div>
    </>
  )
}

function Outcome({ task }: { task: PlanTask }) {
  return (
    <>
      {task.references?.map(ref => (
        <p className="text-sm" key={ref.id + ref.section}>
          引用 · {ref.title} · 第 {ref.section} 节
        </p>
      ))}
      {task.experience_refs?.map(ref => (
        <Button
          key={ref.id}
          onClick={() =>
            host.navigate(scopePath('/operator?view=experience&record=' + encodeURIComponent(ref.id), task))
          }
          variant="link"
        >
          查看采用的经验 · 版本 {ref.revision}
        </Button>
      ))}
      {task.manuscripts?.map(m => (
        <div key={m.id}>
          <p>
            {m.title} · 第 {m.revision + 1} 版 {m.account}{' '}
            {m.reviewer === 'human' ? '人工审核' : m.reviewer === 'automatic' ? '自动审核' : ''}{' '}
            {m.publish_at && formatTimestamp(m.publish_at)}
          </p>
          {m.detail && <p>{m.detail}</p>}
          {m.tab && (
            <Button
              onClick={() =>
                host.navigate(
                  scopePath('/content?tab=' + m.tab + '&record=' + encodeURIComponent(m.action_id || m.id), task)
                )
              }
              variant="link"
            >
              查看稿件与回执
            </Button>
          )}
        </div>
      ))}
    </>
  )
}

const needsReview = new Set(['failed', 'expired', 'needs_attention', 'paused', 'interrupted'])

function groupFor(status: string) {
  if (status === 'review' || status === 'manual') {
    return 'decision'
  }

  if (needsReview.has(status)) {
    return 'issue'
  }

  if (status === 'running') {
    return 'running'
  }

  if (status === 'ready') {
    return 'ready'
  }

  return 'closed'
}

const groups = {
  decision: { title: '等我处理', icon: 'clock', tone: 'text-(--ui-orange)' },
  issue: { title: '需要核对', icon: 'warning', tone: 'text-destructive' },
  running: { title: '正在进行', icon: 'play', tone: 'text-primary' },
  ready: { title: '待执行', icon: 'circle-dashed', tone: 'text-muted-foreground' },
  closed: { title: '其他执行记录', icon: 'history', tone: 'text-muted-foreground' }
}

type Group = keyof typeof groups

function taskTone(status: string) {
  if (status === 'completed' || status === 'handled') {
    return 'success'
  }

  if (needsReview.has(status)) {
    return 'destructive'
  }

  if (status === 'review' || status === 'manual') {
    return 'warn'
  }

  return status === 'running' ? 'default' : 'muted'
}

const taskNames: Record<string, string> = {
  收到通知处理: '处理通知',
  内容生产: '写稿',
  日内改排: '调整今日安排',
  平台专项研读: '研究平台',
  资料整理与归类: '整理资料',
  稿件审核修复: '修改待完善稿件',
  条件回关: '按条件回关'
}

interface TaskInfoProps {
  task: PlanTask
  expanded: boolean
}

function taskAccount(task: PlanTask) {
  return [task.account, task.authorization].filter(Boolean).join(' · ')
}

function TaskInfo({ task, expanded }: TaskInfoProps) {
  const waiting = task.status === 'review'
  const attention = waiting || task.status === 'manual'
  const issue = needsReview.has(task.status)
  const label = waiting ? '待确认' : states[task.status] || task.status
  const summary = taskAccount(task)

  return (
    <div className="min-w-0 space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">{taskNames[task.label] || task.label}</h3>
        <Badge variant={taskTone(task.status)}>{label}</Badge>
        {task.priority === 'first' && <span className="text-xs text-(--ui-orange)">优先</span>}
        {task.priority === 'later' && <span className="text-xs text-muted-foreground">稍后</span>}
      </div>
      <TaskMeta task={task} />
      {attention && summary && <p className="text-xs text-muted-foreground">{summary}</p>}
      {waiting && <p>{task.question || (task.proposed_skip ? '要跳过这项任务吗？' : '按当前要求执行吗？')}</p>}
      {attention && task.instruction && <p className="whitespace-pre-wrap">{task.instruction}</p>}
      {(issue || attention) && task.detail && (
        <p className={'whitespace-pre-wrap text-(--ui-text-secondary) ' + (expanded || waiting ? '' : 'line-clamp-2')}>
          {taskDescription(task.detail,expanded)}
        </p>
      )}
    </div>
  )
}

function TaskBasis({ task }: { task: PlanTask }) {
  return (
    <details className="space-y-2">
      <summary className="cursor-pointer text-xs text-muted-foreground">任务依据与调整记录</summary>
      {task.objectives && (
        <p className="text-muted-foreground">
          目标版本 {task.objectives.revision} ·{' '}
          {[task.objectives.quarter, task.objectives.month, task.objectives.week].filter(Boolean).join(' / ')}
        </p>
      )}
      {task.reason && <p>{task.reason}</p>}
      {task.basis?.map((item, index) => (
        <p className="text-muted-foreground" key={index}>
          {item}
        </p>
      ))}
      <TaskHistory changes={task.changes || []} current={task.decision_revision} />
    </details>
  )
}

export function TaskDetails({ task, expanded }: TaskInfoProps) {
  const attention = task.status === 'review' || task.status === 'manual'
  const summary = taskAccount(task)

  return (
    <div className="col-span-full space-y-2 rounded-lg bg-muted/50 p-3" hidden={!expanded}>
      {task.owner && (
        <p className="text-muted-foreground">负责人 · {task.owner === '业务 Agent' ? '运营助手' : task.owner}</p>
      )}
      {!!task.window?.length && <p className="text-muted-foreground">工作时段 · {task.window.join(' – ')}</p>}
      {!attention && summary && <p className="text-muted-foreground">{summary}</p>}
      {task.expected_output && <p>预期结果 · {task.expected_output}</p>}
      {!attention && task.instruction && <p>{task.instruction}</p>}
      {!needsReview.has(task.status) && !attention && task.detail && (
        <p className="whitespace-pre-wrap">{task.detail}</p>
      )}
      <Outcome task={task} />
      <TaskBasis task={task} />
      {task.status === 'completed' && (
        <Button
          onClick={() => host.navigate(scopePath('/operator?view=experience&feedback=topic', task))}
          size="inline"
          variant="link"
        >
          记录本主题的运营反馈
        </Button>
      )}
    </div>
  )
}

export function TaskRow({ task, onChange, disabled }: TaskProps & { disabled?: boolean }) {
  const waiting = task.status === 'review'
  const manual = task.status === 'manual'
  const issue = needsReview.has(task.status)
  const [expanded, setExpanded] = useState(false)
  const showActions = task.status === 'ready' || waiting
  const done = task.status === 'completed' || task.status === 'handled'
  const group = groups[groupFor(task.status)]

  return (
    <article className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-2 py-3 text-sm [overflow-wrap:anywhere] @[36rem]:grid-cols-[auto_minmax(0,1fr)_auto]">
      <span
        className={
          'grid size-9 place-items-center rounded-lg bg-current/10 ' + (done ? 'text-(--ui-green)' : group.tone)
        }
      >
        <Codicon name={done ? 'check' : group.icon} size={18} />
      </span>
      <TaskInfo expanded={expanded} task={task} />
      <div className="col-span-full flex min-w-0 flex-wrap items-center gap-2 @[22rem]:pl-12 @[36rem]:col-span-1 @[36rem]:justify-end @[36rem]:pl-0 has-[fieldset_button[aria-expanded=true]]:col-span-full">
        {issue && (
          <Button
            aria-label="核对该主题的执行记录"
            onClick={() => host.navigate(recentRunsLink(task))}
            size="sm"
            variant="outline"
          >
            查看记录
          </Button>
        )}
        {manual && (
          <fieldset disabled={disabled}>
            <Button onClick={() => void onChange(task, 'finish')} size="sm">
              标为已处理
            </Button>
          </fieldset>
        )}
        {!showActions && task.can_undo && (
          <fieldset disabled={disabled}>
            <UndoAdjustment key={task.revision} onChange={onChange} task={task} />
          </fieldset>
        )}
        {showActions && (
          <fieldset className="min-w-0 has-[button[aria-expanded=true]]:grow" disabled={disabled}>
            <TaskControls onChange={onChange} task={task} />
          </fieldset>
        )}
        <Button aria-expanded={expanded} onClick={() => setExpanded(!expanded)} size="sm" variant="ghost">
          {expanded ? '收起' : '详情'}
          <Codicon name={expanded ? 'chevron-up' : 'chevron-down'} />
        </Button>
      </div>
      <TaskDetails expanded={expanded} task={task} />
    </article>
  )
}

interface ListProps {
  tasks: PlanTask[]
  onChange: TaskProps['onChange']
  disabled?: boolean
  overview?: boolean
  history?: boolean
}

interface AgendaSummaryProps {
  groupsByStatus: Record<Group, PlanTask[]>
  filter: Group | 'all'
  select: (value: Group | 'all') => void
  complete: number
  history?: boolean
  total: number
}

function AgendaSummary({ groupsByStatus, filter, select, complete, total, history }: AgendaSummaryProps) {
  const attention = groupsByStatus.decision.length
  const active = groupsByStatus.running.length + groupsByStatus.ready.length
  const headline = history ? '当日任务' : attention ? `${attention} 项需要你处理` : active || groupsByStatus.issue.length ? '暂无需要你确认的任务' : '任务已结束'
  const filters = (Object.keys(groups) as Group[]).filter(k => k !== 'closed' && groupsByStatus[k].length > 0)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4 rounded-xl bg-linear-to-r from-primary/[0.085] to-primary/[0.025] px-5 py-4">

        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-lg font-semibold">{headline}</p>
          <p className="text-xs text-(--ui-text-secondary)">
            共 {total} 项，已完成 {complete} 项
          </p>
        </div>
      </div>
      {filters.length > 0 && (
        <div aria-label="筛选任务" className="flex flex-wrap items-center gap-1" role="group">
          <Button
            aria-pressed={filter === 'all'}
            onClick={() => select('all')}
            size="sm"
            variant={filter === 'all' ? 'secondary' : 'ghost'}
          >
            全部任务
          </Button>
          {filters.map(key => (
            <Button
              aria-label={groups[key].title + ' ' + groupsByStatus[key].length + ' 项'}
              aria-pressed={filter === key}
              key={key}
              onClick={() => select(filter === key ? 'all' : key)}
              size="sm"
              variant={filter === key ? 'secondary' : 'ghost'}
            >
              {groups[key].title}
              <span className={'font-semibold tabular-nums ' + groups[key].tone}>{groupsByStatus[key].length}</span>
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}

export function TaskList({ tasks, onChange, disabled, overview, history }: ListProps) {
  const [selected, select] = useState<Group | 'all'>('all')
  const byGroup: Record<Group, PlanTask[]> = { decision: [], issue: [], running: [], ready: [], closed: [] }

  for (const task of tasks) {
    byGroup[groupFor(task.status)].push(task)
  }

  const filter = selected !== 'all' && byGroup[selected].length ? selected : 'all'
  const complete = tasks.filter(t => t.status === 'completed').length
  const row = (task: PlanTask) => <TaskRow disabled={disabled} key={task.id} onChange={onChange} task={task} />
  const keys = Object.keys(groups) as Group[]

  return (
    <div>
      {overview && Boolean(tasks.length) && (
        <AgendaSummary complete={complete}
          filter={filter}
          groupsByStatus={byGroup}
          history={history}
          select={select}
          total={tasks.length}
        />
      )}
      {keys.map(key => {
        const list = byGroup[key]

        if (!list.length) {
          return null
        }

        const title = groups[key].title + ' · ' + list.length

        if (key === 'closed') {
          return (
            <details className="pt-3 text-sm" hidden={filter !== 'all'} key={key}>
              <summary className="cursor-pointer text-muted-foreground">{title}</summary>
              <div className="divide-y divide-(--ui-stroke-tertiary)">{list.map(row)}</div>
            </details>
          )
        }

        return (
          <section
            className="border-b border-(--ui-stroke-tertiary)"
            hidden={filter !== 'all' && filter !== key}
            key={key}
          >
            <h2 className={overview ? 'sr-only' : 'flex items-center gap-2 text-sm font-semibold'}>
              <Codicon className={groups[key].tone} name={groups[key].icon} />
              {title}
            </h2>
            <div className="divide-y divide-(--ui-stroke-tertiary)">{list.map(row)}</div>
          </section>
        )
      })}
    </div>
  )
}

export function PlanCard({ plan }: { plan: BusinessCard }) {
  const topic = plan.tasks[0]?.topic_id || plan.topic_id

  if (!topic) {
    return null
  }

  const waiting = plan.tasks.filter(t => t.status === 'review')

  const focus = waiting.length
    ? waiting
    : plan.tasks.filter(t => t.status === 'running' || t.status === 'ready' || t.status === 'manual')

  const running = plan.tasks.find(t => t.status === 'running')
  const reply = plan.followups?.[0]
  const drafts = new Map<string, string>()

  for (const task of plan.tasks) {
    for (const m of task.manuscripts ?? []) {
      if (m.tab === 'drafts') {
        drafts.set(scopePath('/content?tab=drafts&record=' + encodeURIComponent(m.id), task), m.title)
      }
    }
  }

  const draft = drafts.keys().next().value

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-3">
        {running && <span>正在做 · {running.label}</span>}
        {plan.briefing && (
          <span>
            已完成 {plan.briefing.finished} 项{plan.briefing.issues ? '，需跟进 ' + plan.briefing.issues + ' 项' : ''}
          </span>
        )}
        {draft && (
          <Button onClick={() => host.navigate(draft)} size="sm" title={drafts.get(draft)} variant="link">
            看草稿（{drafts.size}）
          </Button>
        )}
        {reply && (
          <Button
            onClick={() =>
              host.navigate(scopePath('/interactions?tab=messages&record=' + encodeURIComponent(reply.id), reply))
            }
            size="sm"
            variant="link"
          >
            跟进互动（{plan.followups?.length}）
          </Button>
        )}
      </div>
      <details>
        <summary className="cursor-pointer">
          今日计划 · {plan.tasks.length} 项{waiting.length ? ' · ' + waiting.length + ' 项待决定' : ''}
        </summary>
        {focus.slice(0, 3).map(task => (
          <p key={task.id}>
            {task.topic} · {task.label} · {(task.status === 'review' && task.question) || task.reason}
          </p>
        ))}
        {!!plan.followups?.length && <p>还有 {plan.followups.length} 条互动待跟进</p>}
        {!!plan.reports?.length && <p>今日已生成 {plan.reports.length} 份日结</p>}
        <Button
          onClick={() =>
            host.navigate(
              scopePath('/operator', { business_id: plan.business_id, topic_id: focus[0]?.topic_id || topic })
            )
          }
          variant="link"
        >
          打开完整计划
        </Button>
      </details>
    </>
  )
}

export function PendingMessages({ plan }: { plan: BusinessCard }) {
  if (!plan.followups?.length) {
    return null
  }

  return (
    <details className="space-y-2">
      <summary className="cursor-pointer font-medium text-primary">待跟进消息 · {plan.followups.length}</summary>
      {plan.followups.map(row => (
        <div className="flex flex-wrap items-center gap-2" key={row.id}>
          <span>
            {row.topic} · {row.detail}
          </span>
          <Button
            onClick={() =>
              host.navigate(scopePath('/interactions?tab=messages&record=' + encodeURIComponent(row.id), row))
            }
            variant="link"
          >
            打开原对话
          </Button>
        </div>
      ))}
    </details>
  )
}

function TaskMeta({ task }: { task: PlanTask }) {
  const metadata = [task.topic, task.platform].filter(Boolean)
  const waiting = task.status === 'review'

  return (
    <p className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
      <span>{metadata.join(' · ')}</span>
      {task.publish_at && <span>排期 {formatTimestampMinute(task.publish_at)}</span>}
      {waiting && task.deadline && (
        <span className="text-(--ui-orange)">{formatTimestampMinute(task.deadline)} 前确认</span>
      )}
    </p>
  )
}

function taskDescription(detail:string,expanded:boolean) {
  return expanded ? detail : reason(detail) || '查看详情了解原因'
}
