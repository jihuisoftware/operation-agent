import { Badge } from '@hermes/plugin-sdk'

import type { CreativeBrief } from './creative-card'

type Judgment = '可写' | '待补素材' | '待本人判断' | '本轮跳过'

export interface Sharing {
  decision: Judgment
  state: Judgment
  detail: string
  reason: string
  gap: string
  form: string
  division?: string
  material: string
  kept?: boolean
}

interface Proposal {
  creative_brief?: CreativeBrief
  manual_only?: boolean
}

export function judgment(card: CreativeBrief): Judgment {
  if (card.missing) { return '待补素材' }
  const state = card.sharing?.state

  return state === '可写' || state === '本轮跳过' || state === '待补素材' ? state : '待本人判断'
}

export function automatic(row: Proposal) {
  return !row.manual_only && (!row.creative_brief || judgment(row.creative_brief) === '可写')
}

export function ValueCounts({ rows }: { rows: Proposal[] }) {
  const counts = { 可自动写: 0, 仅手动: 0, 待补素材: 0, 待本人判断: 0, 本轮跳过: 0 }

  for (const row of rows) {
    if (!row.creative_brief) { continue }
    const state = judgment(row.creative_brief)

    if (state === '可写') {
      counts[row.manual_only ? '仅手动' : '可自动写']++
    } else {
      counts[state]++
    }
  }

  return <div aria-label="本轮选题判断" className="flex flex-wrap gap-x-4 gap-y-1 text-sm tabular-nums">
    {Object.entries(counts).map(([name, count]) => (count > 0 || name === '可自动写')
      ? <span key={name}>{name} {count} 题</span> : null)}
  </div>
}

export function TopicValue({ card }: { card: CreativeBrief }) {
  const summary = card.sharing
  const state = judgment(card)
  const gap = card.missing || summary?.gap

  return <div className="space-y-1 break-words text-sm">
    <div className="flex flex-wrap items-center gap-2">
      <Badge variant={state === '可写' ? 'success' : 'muted'}>{state}</Badge>
      {summary && <span>建议形式 · {summary.form}</span>}
    </div>
    <p>分享看点 · {summary?.detail || card.focus}</p>
    {summary?.division && <p>{summary.division}</p>}
    {summary && <p>所需素材 · {summary.material}</p>}
    {gap && <p className="text-destructive">{gap}</p>}
    <p className="text-xs text-muted-foreground">
      {summary?.kept && '本人已选用 · 原判断依据 · '}
      {summary?.reason || '旧版候选缺少分享判断，请核对看点后再锁定。'}
    </p>
  </div>
}
