import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'

export type BatchOperation = 'generate' | 'approve' | 'execute'

interface Candidate {
  id: string
  kind: string
  revision: string
  read_only?: boolean
  flow_state: string
  state: string
}

interface Props {
  ctx: PluginContext
  platform: string
  source: string
  state: string
  disabled: boolean
  busy: BatchOperation | null
  setBusy: (value: BatchOperation | null) => void
  report: (notice: string) => void
  complete: (operation: BatchOperation, count: number) => void
}

async function collect(ctx: PluginContext, platform: string, source: string, operation: BatchOperation, signal: AbortSignal) {
  const stage = { generate: 'generate', approve: 'review', execute: 'execute' }[operation]
  const rows = new Map<string, Candidate>()
  let before: string | null = '0'

  do {
    const query = new URLSearchParams({ platform, source, state: 'flow_' + stage, before })
    const page: { items: Candidate[]; next: string | null } = await ctx.rest('/messages?' + query)
    if (signal.aborted) break
    for (const row of page.items) {
      if (row.read_only || row.flow_state !== stage || !['reply', 'follow'].includes(row.kind)) continue
      if (operation === 'approve' && row.state !== 'review_pending') continue
      if (operation === 'execute' && row.state !== 'review_approved') continue
      rows.set(row.id, row)
    }
    before = page.next
  } while (before)

  return rows
}

export function MessageBatchActions({ ctx, platform, source, state, disabled, busy, setBusy, report, complete }: Props) {
  const active = useRef<AbortController | null>(null)
  useEffect(() => {
    setBusy(null)
    return () => {
      active.current?.abort()
      active.current = null
    }
  }, [ctx, platform, source, setBusy])

  async function run(operation: BatchOperation) {
    if (active.current) return
    const task = new AbortController()
    active.current = task
    setBusy(operation)
    const generating = operation === 'generate'
    const approving = operation === 'approve'
    const verb = generating ? '生成' : approving ? '通过' : '执行'
    const finding = generating
      ? '正在查找等待 AI 生成的通知…'
      : approving
        ? '正在查找待审核方案…'
        : '正在查找待执行方案…'
    report(finding)
    let count = 0

    try {
      const rows = await collect(ctx, platform, source, operation, task.signal)
      if (task.signal.aborted) return
      if (!rows.size) {
        report(
          generating
            ? '当前筛选下没有可由本主题生成方案的通知。'
            : approving
              ? '当前筛选下没有可由本主题通过的待审核方案。'
              : '当前筛选下没有可由本主题执行的待执行方案。'
        )
        return
      }
      const confirmed = generating || window.confirm(
        approving
          ? `通过当前平台和来源筛选下的 ${rows.size} 条待审核方案？有动作的消息会进入待执行；无需处理的消息将直接办结。`
          : `执行当前平台和来源筛选下已通过的 ${rows.size} 条方案？点赞、回复和回关将提交到平台。`
      )
      if (!confirmed) {
        report('')
        return
      }
      for (const row of rows.values()) {
        if (task.signal.aborted) return
        report(`正在${verb}第 ${count + 1} / ${rows.size} 条互动方案…`)
        await ctx.rest('/messages/' + encodeURIComponent(row.id), {
          method: 'POST',
          body: { operation, revision: row.revision },
          ...(generating ? { timeoutMs: 300000 } : {})
        })
        count++
      }
      if (!task.signal.aborted) {
        report(
          generating
            ? `已生成 ${count} 条互动方案，请审核。`
            : approving
              ? `已通过 ${count} 条方案，有动作的消息已进入待执行。`
              : `已提交执行 ${count} 条已通过方案。`
        )
      }
    } catch (error) {
      if (!task.signal.aborted) report(`本次已${verb} ${count} 条，已停止：${String(error)}`)
    } finally {
      if (!task.signal.aborted) {
        active.current = null
        setBusy(null)
        complete(operation, count)
      }
    }
  }

  const unavailable = !!busy || disabled || source === 'reaction'
  return <>
    <Button disabled={unavailable} onClick={() => void run('generate')} size="sm"
      title="为当前平台和来源下属于本主题的待生成通知拟定方案">
      {busy === 'generate' ? '正在生成…' : '一键互动生成'}
    </Button>
    {state === 'flow_review' && (
      <Button disabled={unavailable} onClick={() => void run('approve')} size="sm"
        title="批量通过当前平台和来源下属于本主题的待审核方案">
        {busy === 'approve' ? '正在通过…' : '一键通过'}
      </Button>
    )}
    {state === 'flow_execute' && (
      <Button disabled={unavailable} onClick={() => void run('execute')} size="sm"
        title="批量执行当前平台和来源下已通过的待执行方案">
        {busy === 'execute' ? '正在执行…' : '一键执行'}
      </Button>
    )}
  </>
}
