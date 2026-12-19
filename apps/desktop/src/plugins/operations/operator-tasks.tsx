import { Badge, Button, formatTimestamp, host } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { recentRunsLink } from './workspace-navigation'
import { scopePath } from './workspace-state'

interface PlanChange {
  alternatives?: { score: number; instruction: string; reason: string; factors: number[] }[]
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
  id: string
  topic: string
  topic_id: string
  label: string
  status: string
  revision: number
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
  take: '人工接手',
  finish: '办结',
  edit: '修改要求',
  approve: '批准执行',
  skip: '跳过',
  hold: '转为待审',
  trial: '今天试一次'
}

function TaskHistory({ changes }: { changes: PlanChange[] }) {
  if (!changes.length) {return null}

  return (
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
            {!entry.previous_instruction && entry.previous_reason && <p>原计划&emsp;{entry.previous_reason}</p>}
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
                {index > 0 && <p>{option.reason}</p>}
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
  )
}

interface TaskProps {
  task: PlanTask
  onChange: (task: PlanTask, action: string, instruction?: string) => Promise<void>
}

function TaskControls({ task, onChange }: TaskProps) {
  const [draft, setDraft] = useState<{ text: string; revision: number }>()

  const stale =
    draft !== undefined && draft.revision !== task.revision && draft.text !== task.instruction ? draft : undefined

  const editing = draft !== undefined && draft.text !== task.instruction
  const waiting = task.status === 'review'

  return (
    <>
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
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={!editing || Boolean(stale)}
          onClick={() => void onChange(task, 'edit', draft?.text)}
          variant="outline"
        >
          保存本次要求
        </Button>
        <Button disabled={editing} onClick={() => void onChange(task, waiting ? 'approve' : 'hold')}>
          {waiting ? (task.proposed_skip ? '批准跳过' : '批准执行') : '等待审核'}
        </Button>
        <Button disabled={editing} onClick={() => void onChange(task, 'skip')} variant="ghost">
          跳过
        </Button>
        <Button disabled={editing} onClick={() => void onChange(task, 'take')} variant="ghost">
          人工接手
        </Button>
        {editing && (
          <Button onClick={() => setDraft(undefined)} variant="link">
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

function TaskRow({ task, onChange }: TaskProps) {
  const waiting = task.status === 'review'

  return (
    <article className="space-y-2 border-b py-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium">
          {task.topic} · {task.label}
        </h3>
        <Badge variant="muted">{states[task.status] || task.status}</Badge>
        {task.priority === 'first' && <span className="text-sm">优先处理</span>}
        {task.priority === 'later' && <span className="text-sm">稍后处理</span>}
      </div>
      <p className="text-sm text-muted-foreground">
        {task.window.join('–')} · 预期产出 {task.expected_output}
        {task.platform && ' · ' + task.platform + ' · ' + (task.account || '待核对账号')}
      </p>
      <p>
        {task.owner} · {task.authorization} {task.publish_at && ' · 排期 ' + formatTimestamp(task.publish_at)}
      </p>
      {waiting && task.deadline && <p>请在 {formatTimestamp(task.deadline)} 前决定</p>}
      {task.status === 'manual' && <Button onClick={() => void onChange(task, 'finish')}>办结跟进</Button>}
      <Outcome task={task} />
      <details open={waiting}>
        <summary className="cursor-pointer text-sm text-muted-foreground">任务依据与调整记录</summary>
        {task.objectives && (
          <p className="text-sm text-muted-foreground">
            目标版本 {task.objectives.revision} ·{' '}
            {[task.objectives.quarter, task.objectives.month, task.objectives.week].filter(Boolean).join(' / ')}
          </p>
        )}
        <p>{task.reason}</p>
        {task.basis?.map((item, index) => (
          <p className="text-sm text-muted-foreground" key={index}>
            {item}
          </p>
        ))}
        <TaskHistory changes={task.changes || []} />
      </details>
      {waiting && <p className="font-medium">{task.question || '请确认是否按当前要求继续执行'}</p>}
      {task.detail && <p>{task.detail}</p>}
      {needsReview.has(task.status) && (
        <Button onClick={() => host.navigate(recentRunsLink(task))} variant="link">核对该主题的执行记录</Button>
      )}
      {task.status === 'completed' && (
        <Button onClick={() => host.navigate(scopePath('/operator?view=experience&feedback=topic', task))} variant="link">
          记录本主题的运营反馈
        </Button>
      )}
      {task.status === 'ready' || waiting ? (
        <TaskControls onChange={onChange} task={task} />
      ) : (
        task.instruction && <p>{task.instruction}</p>
      )}
    </article>
  )
}

export function TaskList({ tasks, onChange }: { tasks: PlanTask[]; onChange: TaskProps['onChange'] }) {
  const pending = tasks.filter(t => t.status === 'review')
  const running = tasks.filter(t => t.status === 'running')
  const open = tasks.filter(t => t.status === 'ready' || t.status === 'manual')
  const issues = tasks.filter(t => needsReview.has(t.status))
  const closed = tasks.filter(t => !needsReview.has(t.status) && !['running', 'ready', 'review', 'manual'].includes(t.status))
  const row = (task: PlanTask) => <TaskRow key={task.id} onChange={onChange} task={task} />

  return (
    <>
      {!!pending.length && (
        <section>
          <h2 className="font-medium">等我决定 · {pending.length}</h2>
          {pending.map(row)}
        </section>
      )}
      {!!issues.length && (
        <section>
          <h2 className="font-medium">需要核对 · {issues.length}</h2>
          <p className="text-sm text-muted-foreground">先查看原记录和平台结果，确认没有提交后再决定是否重试。</p>
          {issues.map(row)}
        </section>
      )}
      {!!running.length && (
        <section>
          <h2 className="font-medium">正在进行 · {running.length}</h2>
          {running.map(row)}
        </section>
      )}
      {!!open.length && (
        <section>
          <h2 className="font-medium">接下来与跟进 · {open.length}</h2>
          {open.map(row)}
        </section>
      )}
      {!!closed.length && (
        <details>
          <summary className="cursor-pointer">其他执行记录 · {closed.length}</summary>
          {closed.map(row)}
        </details>
      )}
    </>
  )
}

export function PlanCard({ plan }: { plan: BusinessCard }) {
  const topic = plan.tasks[0]?.topic_id || plan.topic_id

  if (!topic) {return null}
  const waiting = plan.tasks.filter(t => t.status === 'review')

  const focus = waiting.length
    ? waiting
    : plan.tasks.filter(t => t.status === 'running' || t.status === 'ready' || t.status === 'manual')

  const running = plan.tasks.find(t => t.status === 'running')
  const reply = plan.followups?.[0]
  const drafts = new Map<string, string>()

  for (const task of plan.tasks) {
    for (const m of task.manuscripts ?? []) {
      if (m.tab === 'drafts')
        {drafts.set(scopePath('/content?tab=drafts&record=' + encodeURIComponent(m.id), task), m.title)}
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
  if (!plan.followups?.length) {return null}

  return (
    <section className="space-y-2">
      <h2 className="font-medium">待确认与跟进 · {plan.followups.length}</h2>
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
    </section>
  )
}
