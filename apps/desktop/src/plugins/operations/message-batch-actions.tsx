import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'

export type BatchOperation = 'generate' | 'approve'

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
  disabled: boolean
  busy: BatchOperation | null
  setBusy: (value: BatchOperation | null) => void
  report: (notice: string) => void
  complete: (operation: BatchOperation, count: number) => void
}

async function collect(ctx: PluginContext, platform: string, source: string, operation: BatchOperation, signal: AbortSignal) {
  const stage = operation === 'generate' ? 'generate' : 'review'
  const rows = new Map<string, Candidate>()
  let before: string | null = '0'

  do {
    const query = new URLSearchParams({ platform, source, state: 'flow_' + stage, before })
    const page: { items: Candidate[]; next: string | null } = await ctx.rest('/messages?' + query)
    if (signal.aborted) break
    for (const row of page.items) {
      if (row.read_only || row.flow_state !== stage || !['reply', 'follow'].includes(row.kind)) continue
      if (operation === 'approve' && row.state !== 'review_pending') continue
      rows.set(row.id, row)
    }
    before = page.next
  } while (before)

  return rows
}

export function MessageBatchActions({ ctx, platform, source, disabled, busy, setBusy, report, complete }: Props) {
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
    const verb = generating ? '生成' : '批准'
    report(generating ? '正在查找等待 AI 生成的通知…' : '正在查找待审核方案…')
    let count = 0

    try {
      const rows = await collect(ctx, platform, source, operation, task.signal)
      if (task.signal.aborted) return
      if (!rows.size) {
        report(generating ? '当前筛选下没有可由本主题生成方案的通知。' : '当前筛选下没有可由本主题执行的待审核方案。')
        return
      }
      if (!generating && !window.confirm(`批准当前平台和来源筛选下的 ${rows.size} 条待审核方案？点赞、回复和回关将提交执行，选择不做处理的消息将直接办结。`)) {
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
        report(generating ? `已生成 ${count} 条互动方案，请审核。` : `已批准 ${count} 条方案。有动作的已提交执行，无动作的已办结。`)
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
    <Button disabled={unavailable} onClick={() => void run('approve')} size="sm"
      title="批量批准当前平台和来源下属于本主题的待审核方案并提交执行">
      {busy === 'approve' ? '正在批准…' : '一键执行'}
    </Button>
  </>
}
