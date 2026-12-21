import { Button, ConfirmDialog, formatTimestamp } from '@hermes/plugin-sdk'
import { useState } from 'react'

export interface LostWindow {
  fence: number | null
  review: string | null
}

interface LostWindowProps {
  lost: LostWindow
  kind: 'publish' | 'comment' | 'notification'
  busy: boolean
  stop: (review: string) => void
}

export function LostPreparation({ lost, kind, busy, stop }: LostWindowProps) {
  const [open, setOpen] = useState(false)
  const { fence, review } = lost

  if (!review || !Number.isSafeInteger(fence)) {
    return <p role="status">原执行窗口已失联，无法排除已经提交。请等待原回执并核对平台记录，不要重复提交。</p>
  }

  const action = {publish:'发布', comment:'评论', notification:'通知处理'}[kind]
  const next = kind === 'notification' ? '整份方案将退回待审核，必须重新审核才能执行。' : ''

  return <div className="space-y-2 rounded border p-3 text-sm">
    <p>原执行窗口已失联。执行序号 {fence} 尚未取得{action}许可。可以等待原窗口恢复，也可以结束本次准备。</p>
    <Button disabled={busy} onClick={() => setOpen(true)} size="sm" variant="outline">结束本次准备</Button>
    {open && !busy && <ConfirmDialog confirmLabel="确认结束准备" description={
      `执行序号 ${fence} 将停止，原窗口不能继续${action}。${next}不会自动重发或退还已占用的额度。若窗口已经恢复或许可状态变化，系统会保留任务。`
    } dismissOnConfirm onClose={() => setOpen(false)} onConfirm={() => stop(review)} open title={`结束这次${action}准备？`} />}
  </div>
}

export interface WriteHistoryItem {
  operator_stopped?: boolean
  generation: number
  fence: number
  permits: { operation: string; consumed: number }[]
  receipts: { outcome: string; received: number }[]
}

const results: Record<string, string> = {
  published: '已核实发布', confirmed: '已确认', submitted: '已提交，待平台核对', unknown: '结果未知',
  failed: '执行失败', blocked: '已停止', cancelled: '已取消'
}

function when(seconds: number) {
  return formatTimestamp(new Date(seconds * 1000).toISOString())
}

export function WriteHistory({ items }: { items?: WriteHistoryItem[] }) {
  if (!items?.length) { return null }

  return <details className="space-y-2 text-sm">
    <summary className="cursor-pointer font-medium">提交许可与回执（最近 {items.length} 次）</summary>
    <p className="text-muted-foreground">取得许可后可能在点击前断线。请以平台核对结果为准，结果未知时不要重复提交。</p>
    {items.map(item => <div key={item.fence}>
      <p>执行序号 {item.fence} · 连接代次 {item.generation}</p>
      {!item.permits.length && <p>未查到本次提交许可记录</p>}
      {item.permits.map(entry => <p key={entry.operation}>已发放一次性许可 · {when(entry.consumed)}</p>)}
      {item.operator_stopped ? <p>操作员已结束准备，原窗口不能继续提交</p> : !item.receipts.length && <p>尚未收到执行回执</p>}
      {item.receipts.map((receipt, index) => <p key={index}>
        {results[receipt.outcome] ?? '需核对'} · {when(receipt.received)}
      </p>)}
    </div>)}
  </details>
}
