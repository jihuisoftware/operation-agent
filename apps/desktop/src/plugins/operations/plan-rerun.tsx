import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'

import { DataDialog } from './data-dialog'
import { scopePath } from './workspace-state'
import type { SummaryRow } from './workspace-summary'

const states: Record<string, string> = {
  pending: '排队中', running: '执行中', completed: '已完成', failed: '执行失败',
  interrupted: '执行中断', expired: '已失效', paused: '已暂停', skipped: '已跳过',
  needs_attention: '待处理', cancelled: '已取消'
}

export interface PlanRerun {
  id: string
  state: string
  detail: string
  day: string
  created: string
  ended?: string | null
  steps?: { stage: string; title: string; state: string; detail: string }[]
}

interface Props {
  ctx: PluginContext
  disabled: boolean
  refresh: () => Promise<void>
  row: SummaryRow
}

export function PlanRerunButton({ ctx, disabled, refresh, row }: Props) {
  const sending = useRef(false)
  const request = useRef<{ version: number; id: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [receipt, setReceipt] = useState<PlanRerun | null>(null)
  const [error, setError] = useState('')
  const latest = row.rerun
  const rerun = receipt && (!latest || receipt.created > latest.created) ? receipt : latest
  const runningModule = rerun?.steps?.find(step => step.state === 'running')
  const active = rerun?.state === 'pending' || rerun?.state === 'running'

  async function submit() {
    if (sending.current || disabled || active) {return}

    if (!window.confirm(`重新执行「${row.name}」的运营计划？当前步骤结束后，将重跑所有已启用模块，包括今天已完成的模块。重跑成功后跳过今天剩余的常规排程，单独排期的稿件继续按原安排发布。`)) {return}
    sending.current = true
    setBusy(true)
    setError('')

    if (request.current?.version !== row.version) {
      request.current = { version: row.version, id: crypto.randomUUID() }
    }

    try {
      const path = scopePath('/plan/rerun', { business_id: row.business_id, topic_id: row.id })

      const result = await ctx.rest<PlanRerun>(path, {
        method: 'POST', body: { request_id: request.current.id, version: row.version }
      })

      setReceipt(result)
      request.current = null
    } catch (reason) {
      setError(String(reason))
    } finally {
      await refresh()
      sending.current = false
      setBusy(false)
    }
  }

  return <>
    <Button aria-label="重新执行本计划" disabled={disabled || busy || active} onClick={() => void submit()} size="sm" variant="ghost">重新执行</Button>
    {error && <p className="basis-full text-xs text-destructive" role="alert">{error}</p>}
    {rerun && <div className="flex basis-full flex-wrap items-center gap-2 text-xs">
      <span>重新执行 · {rerun.day} · {states[rerun.state]}</span>
      <DataDialog label="执行详情" title={row.name}>
      <p className="whitespace-pre-line">{runningModule ? `正在执行：${runningModule.title}` : rerun.detail}</p>
      {rerun.ended && <time>{new Date(rerun.ended).toLocaleString('zh-CN')}</time>}
      {rerun.steps?.map(step => <p key={step.stage}>{step.title} · {states[step.state] ?? step.state} · {step.detail}</p>)}
    </DataDialog></div>}
  </>
}
