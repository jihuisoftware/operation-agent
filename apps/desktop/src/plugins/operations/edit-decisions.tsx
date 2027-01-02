import { Button, formatTimestampMinute } from '@hermes/plugin-sdk'
import { useState } from 'react'

const fields = { length: '篇幅', headline: '标题', avoid: '避免使用' }

const reasons = {
  history: '缺少连续的偏好历史，无法核对原值。',
  changed: '这项偏好后来改过，保留后来的设置。',
  expired: '已不在忽略列表中。'
}

export interface EditDecision {
  id: string
  field: keyof typeof fields
  kind: 'accept' | 'ignore'
  scene: string
  time: string
  evidence: string
  before?: string
  after?: string
  can_undo: boolean
  undone?: string
  blocked?: keyof typeof reasons
}

interface Props {
  items?: EditDecision[]
  disabled: boolean
  undo: (id: string) => Promise<void>
}

function DecisionAction({ item, disabled, undo }: Omit<Props, 'items'> & { item: EditDecision }) {
  const [pending, confirm] = useState(false)
  const ignored = item.kind === 'ignore'
  const action = ignored ? '取消忽略' : '撤销采纳'

  if (item.undone) {
    return <p className="text-xs text-muted-foreground">{formatTimestampMinute(item.undone)} · {ignored ? '已取消忽略' : '已撤销采纳'}</p>
  }

  if (!item.can_undo) {
    return <p className="text-xs text-muted-foreground">{item.blocked && reasons[item.blocked]}</p>
  }

  if (!pending || disabled) {
    return <Button disabled={disabled} onClick={() => confirm(true)} size="sm" variant="outline">
      {action}
    </Button>
  }

  return <div className="space-y-2">
    <p className="text-xs">{ignored ? '偏好保持不变。只有当前稿件仍支持这条建议时，才会重新显示。'
      : '只恢复这一项，保留其他修改。相同依据的建议不会再次提示。'}</p>
    <div className="flex flex-wrap gap-2">
      <Button onClick={() => {
        confirm(false)
        void undo(item.id)
      }} size="sm">确认{action}</Button>
      <Button onClick={() => confirm(false)} size="sm" variant="ghost">取消</Button>
    </div>
  </div>
}

export function EditDecisions({ items, disabled, undo }: Props) {
  if (!items?.length) {return null}

  return <details className="space-y-2 text-sm">
    <summary className="cursor-pointer font-medium">改稿建议记录 · {items.length} 条</summary>
    <p className="text-xs text-muted-foreground">最近 30 条采纳和忽略决定。撤销不改写已有稿件或发布安排。</p>
    <ol aria-label="改稿建议记录" className="max-h-80 divide-y overflow-y-auto">
      {items.map(item => <li className="space-y-2 py-3" key={item.id}>
        <p className="font-medium">{fields[item.field]} · {item.kind === 'ignore' ? '已忽略' : '已采纳'}</p>
        <p className="text-xs text-muted-foreground">{formatTimestampMinute(item.time)} · {item.scene}</p>
        <p>{item.evidence}</p>
        {item.before !== undefined && <p className="break-words text-xs">
          采纳前「{item.before || '未填写'}」 → 采纳后「{item.after || '未填写'}」
        </p>}
        <DecisionAction disabled={disabled} item={item} undo={undo} />
      </li>)}
    </ol>
  </details>
}
