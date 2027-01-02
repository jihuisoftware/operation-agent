import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { AgentTurns } from './agent-turns'
import { stageLabels } from './blueprint-types'
import { modelRoleLabel, UsageFacts } from './overview-activity'
import { RunState, runStates } from './overview-ui'
import { RunComparison } from './run-comparison'
import { RunOutputs } from './run-outputs'
import type { DraftAttempts, Snapshot, Step, Totals } from './run-receipt-types'
import type { StageRun } from './types'
import { type OperationScope, scopePath } from './workspace-state'

interface Props {
  ctx: PluginContext
  scope: OperationScope
  run: StageRun
}

const labels: Record<string, string> = {
  ...stageLabels,
  study: '行业研读与平台发现',
  platform_study: '平台专项研读',
  trial: '试运营样稿',
  learn: '主动学习',
  browse: '随便逛逛',
  replan: '日内改排',
  custom: '自定义步骤'
}

function Stats({ usage }: { usage: Totals | null }) {
  if (!usage) {
    return <p className="text-muted-foreground">未记录模型调用</p>
  }

  const counts = ['调用 ' + usage.requests + ' 次']

  if (usage.followups) {
    counts.push('追加 ' + usage.followups + ' 次')
  }

  if (usage.exempt) {
    counts.push('不占日常额度 ' + usage.exempt + ' 次')
  }

  if (usage.images) {
    counts.push('生成图片 ' + usage.images + ' 次')
  }

  if (usage.pending) {
    counts.push('待回执 ' + usage.pending + ' 次')
  }

  return (
    <div className="space-y-0.5 tabular-nums">
      <p className="font-medium text-foreground">{counts.join(' · ')}</p>
      <UsageFacts item={usage} />
      {usage.missing_details && <p>部分底层请求缺少明细</p>}
    </div>
  )
}

function Breakdown({ step }: { step: Step }) {
  return (
    <>
      {step.roles.length === 1 && <p>用途 · {modelRoleLabel(step.roles[0].role)}</p>}
      <Stats usage={step.usage} />
      {step.roles.length > 1 && (
        <details>
          <summary className="cursor-pointer py-1 text-foreground">按用途查看 · {step.roles.length} 项</summary>
          <ul className="space-y-2 border-l pl-3">
            {step.roles.map(item => (
              <li key={item.role}>
                <p className="font-medium">{modelRoleLabel(item.role)}</p>
                <Stats usage={item} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}

function Related({ data }: { data: Snapshot }) {
  if (data.group === 'single') {
    return null
  }

  const title = data.group === 'manual' ? '同批次执行' : '同日同版计划执行'

  return (
    <section aria-label={title} className="space-y-2 border-t pt-3">
      <h4 className="font-medium text-foreground">{title} · 含本次</h4>
      <Stats usage={data.total} />
      <ol className="divide-y">
        {data.stages.map(step => {
          const states = Object.entries(step.states).map(
            ([key, count]) => (runStates[key] || '其他状态') + ' ' + count + ' 次'
          )

          return (
            <li className="space-y-1 py-2" key={step.stage}>
              <div className="flex flex-wrap items-baseline justify-between gap-1">
                <strong className="font-medium text-foreground">{labels[step.stage] || '其他步骤'}</strong>
                <span>{states.join(' · ')}</span>
              </div>
              <Breakdown step={step} />
            </li>
          )
        })}
      </ol>
    </section>
  )
}

function InboxDrafts({ attempts }: { attempts?: DraftAttempts }) {
  if (!attempts) {return null}

  return (
    <section aria-label="自动拟稿回执" className="space-y-1 border-t py-2 tabular-nums">
      <h5 className="font-medium text-foreground">
        自动拟稿 · 占用 {attempts.reserved}/{attempts.limit} 个名额 · 涉及 {attempts.sites} 个站点
      </h5>
      <p>已存草稿 {attempts.suggested} 条 · 待补充事实 {attempts.question} 条</p>
      {attempts.pending > 0 && <p>等待拟稿结果 {attempts.pending} 条，可刷新执行回执核对。</p>}
      {attempts.incomplete > 0 && <p className="font-medium text-foreground">
        未保存结果 {attempts.incomplete} 条，请在消息处理中核对原评论。不会自动补拟。
      </p>}
      <p>拟稿不发送回复。名额按尝试计数，实际调用和费用以模型回执为准。</p>
    </section>
  )
}

function Receipt({ data, run, ctx }: { data: Snapshot; run: StageRun; ctx: PluginContext }) {
  return (
    <div className="space-y-3 rounded-lg border bg-muted/20 p-3 text-xs leading-relaxed text-muted-foreground">
      <section aria-label="本次执行回执" className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="font-medium text-foreground">
            本次执行 · {data.day} · 计划版本 {data.version}
          </h4>
          <RunState state={data.run.state} />
        </div>
        {data.run.state !== run.state && <p>任务状态已变化，请刷新核对。</p>}
        <Breakdown step={data.run} />
        <InboxDrafts attempts={data.run.inbox_drafts} />
        <RunOutputs output={data.run.output} stage={data.run.stage} />
        <AgentTurns missing={data.run.missing_turns} turns={data.run.turns} />
      </section>
      {data.comparison && (
        <RunComparison
          ctx={ctx}
          family={data.comparison}
          label={labels[data.run.stage] || '当前步骤'}
          snapshot={data}
        />
      )}
      <Related data={data} />
      <p>按本地回执核对，含失败和中断。追加请求共用同一轮用量，费用按币种分别汇总。底层请求可能包含重试。</p>
    </div>
  )
}

export function RunReceipts({ ctx, scope, run }: Props) {
  const [snapshot, setSnapshot] = useState<{ ctx: PluginContext; data: Snapshot }>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const data = snapshot?.ctx === ctx ? snapshot.data : undefined

  useEffect(() => {
    setBusy(false)
    setError('')

    return () => pending.current?.abort()
  }, [ctx])

  async function read() {
    if (busy) {
      return
    }

    setBusy(true)
    setError('')
    const controller = new AbortController()
    pending.current = controller

    try {
      const url = scopePath('/runs/' + encodeURIComponent(run.id) + '/receipts', scope)
      const result = await ctx.rest<Snapshot>(url)

      if (controller.signal.aborted) {
        return
      }

      if (
        result.scope?.business_id !== scope.business_id ||
        result.scope?.topic_id !== scope.topic_id ||
        result.run?.id !== run.id ||
        (result.day !== run.day && run.day !== undefined) ||
        (result.version !== run.version && run.version !== undefined)
      ) {
        setSnapshot(undefined)
        setError('回执与当前业务、主题或任务不符，请刷新后重试。')

        return
      }

      setSnapshot({ ctx, data: result })
    } catch {
      if (!controller.signal.aborted) {
        setSnapshot(undefined)
        setError('暂时无法核对执行记录，请稍后重试。')
      }
    } finally {
      if (!controller.signal.aborted) {
        setBusy(false)
      }
    }
  }

  return (
    <div className="space-y-2">
      <Button disabled={busy} onClick={() => void read()} size="sm" variant="outline">
        {busy ? '正在核对…' : data ? '刷新执行回执' : '核对执行与消耗'}
      </Button>
      {error && (
        <p className="text-xs text-destructive" role="alert">
          {error}
        </p>
      )}
      {data && <Receipt ctx={ctx} data={data} run={run} />}
    </div>
  )
}
