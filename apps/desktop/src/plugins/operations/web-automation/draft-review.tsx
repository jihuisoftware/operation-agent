import { Button, ConfirmDialog, formatTimestamp } from '@hermes/plugin-sdk'
import { useState } from 'react'

const labels = {
  draft: '已在草稿箱找到',
  public: '已在公开作品中找到',
  handled: '已自行处理',
  reopen: '撤销核对'
}

type Choice = keyof typeof labels

export interface Decision {
  choice: Choice
  position: number
  review: string
}

export interface Review {
  started: string
  resolution?: Exclude<Choice, 'reopen'>
  reviewed_at?: string
  choices?: Partial<Record<Choice, string>>
}

export function validReview(row: Review) {
  const { resolution, choices, reviewed_at } = row
  const closed = resolution !== undefined

  if (closed && (!['draft', 'public', 'handled'].includes(resolution) || !reviewed_at || !Number.isFinite(Date.parse(reviewed_at)))) {
    return false
  }

  if (!choices) {return !closed}

  const keys = Object.keys(choices) as Choice[]

  return keys.length === (closed ? 1 : 3) && keys.every(choice =>
    Object.hasOwn(labels, choice) && (choice === 'reopen') === closed && /^[a-f0-9]{64}$/.test(choices[choice] ?? ''))
}

interface Props {
  row: Review
  actor: string
  position: number
  decide: (decision: Decision) => void
}

export function DraftReview({ row, actor, position, decide }: Props) {
  const [selected, select] = useState<Choice>()
  const { resolution, reviewed_at, choices } = row

  if (!choices) {
    return <p>正在等待网页读回，请稍后刷新填写记录。</p>
  }

  const review = selected && choices[selected]

  return (
    <div className="space-y-1">
      {resolution && reviewed_at && (
        <p>人工核对 · {labels[resolution]} · {formatTimestamp(reviewed_at)}</p>
      )}
      {resolution ? (
        <Button onClick={() => select('reopen')} size="sm" variant="ghost">撤销核对</Button>
      ) : (
        <details>
          <summary className="cursor-pointer">登记人工核对</summary>
          <p className="text-muted-foreground">仍不确定时请保留待核对，不要重新填写。</p>
          <div className="flex flex-wrap gap-2">
            {(['draft', 'public', 'handled'] as const).map(value => (
              <Button key={value} onClick={() => select(value)} size="sm" variant="outline">{labels[value]}</Button>
            ))}
          </div>
        </details>
      )}
      {selected && review && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel={resolution ? '确认撤销核对' : '确认登记核对'}
          description={'账号 ' + actor + ' · ' + formatTimestamp(row.started) + '。' +
            (resolution ? '恢复待核对提醒。' : '只在本机登记，移出待核对清单。') +
            '保留原填写记录和同文防重，不会填写、发布或登记发布成功。'}
          dismissOnConfirm
          onClose={() => select(undefined)}
          onConfirm={() => decide({ choice: selected, position, review })}
          open
          title={resolution ? '撤销这条人工核对？' : '确认「' + labels[selected] + '」？'}
        />
      )}
    </div>
  )
}
