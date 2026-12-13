import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

interface Costs {
  groups: Record<string, { tokens: number; calls: number; unknown: number; missing_price: number }>
  totals: Record<string, number>
}
const labels: Record<string, string> = { text: '文字', vision: '视觉', image: '生图', unknown: '待核对' }
export function DraftCosts({ ctx, id }: { ctx: PluginContext; id: string }) {
  const [value, setValue] = useState<Costs>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const load = async () => {
    setBusy(true)
    setError('')
    try {
      setValue(await ctx.rest<Costs>('/operator/draft-costs?content=' + encodeURIComponent(id)))
    } catch (e) {
      setValue(undefined)
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div>
      <Button variant="link" disabled={busy} onClick={() => void load()}>
        查看本稿生成用量
      </Button>
      {error && <p role="alert">{error}</p>}
      {value && (
        <div className="text-sm text-muted-foreground">
          <p>按生成批次与关联设计记录汇总，同一批次可能包含修订。缺少回执不计为零。</p>
          {Object.keys(value.groups).length === 0 && <p>暂无可关联的回执</p>}
          {Object.entries(value.groups).map(([k, line]) => (
            <p key={k}>
              {labels[k]} · {line.calls} 次 · 已知 {line.tokens} Token · {line.unknown} 次用量未知 ·{' '}
              {line.missing_price} 次价格未知
            </p>
          ))}
          {Object.entries(value.totals).map(([unit, sum]) => (
            <p key={unit}>
              已知费用 {sum.toFixed(6)} {unit}
            </p>
          ))}
          <Button variant="link" onClick={() => setValue(undefined)}>
            收起用量
          </Button>
        </div>
      )}
    </div>
  )
}
