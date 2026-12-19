import { formatTimestamp } from '@hermes/plugin-sdk'

export interface WriteHistoryItem {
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
      {!item.permits.length && <p>未发放提交许可</p>}
      {item.permits.map(entry => <p key={entry.operation}>已发放一次性许可 · {when(entry.consumed)}</p>)}
      {!item.receipts.length && <p>尚未收到执行回执</p>}
      {item.receipts.map((receipt, index) => <p key={index}>
        {results[receipt.outcome] ?? '需核对'} · {when(receipt.received)}
      </p>)}
    </div>)}
  </details>
}
