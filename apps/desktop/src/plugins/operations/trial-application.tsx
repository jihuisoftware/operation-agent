import { Button } from '@hermes/plugin-sdk'
import { useId, useState } from 'react'

export const applicationStates = {
  pending: '尚未确认',
  applied: '已确认采用',
  skipped: '实际未采用',
  withdrawn: '已撤回确认'
}

type Choice = Exclude<keyof typeof applicationStates, 'pending'>

export interface Application {
  state: keyof typeof applicationStates
  version: string
  variable: string
  metric: string
  can_confirm: boolean
}

interface Props {
  review: Application
  change: (action: string, fields: Record<string, string>) => Promise<void>
}

export function TrialApplication({ review, change }: Props) {
  const group = useId()
  const [choice, select] = useState<Choice>()
  const [busy, setBusy] = useState(false)
  const decided = review.state === 'applied' || review.state === 'skipped'

  const save = async () => {
    if (!choice || busy) {return}
    setBusy(true)

    try {
      await change('application', { version: review.version, choice })
      select(undefined)
    } finally {
      setBusy(false)
    }
  }

  return <fieldset className="space-y-2 rounded-md border p-3 text-sm" disabled={busy}>
    <legend className="px-1 font-medium">试验改动 · {applicationStates[review.state]}</legend>
    <p className="break-words">{review.variable}</p>
    <p>观察指标 · {review.metric}</p>
    <p className="text-muted-foreground">请核对上方登记的公开作品。只有确认实际采用的改动才参与效果比较。这里的选择不会发布作品或授权操作。</p>
    {!review.can_confirm && <p role="status">请先核对原账号、作品和试运营状态，暂不能新增确认。</p>}
    {review.can_confirm && <>
      <label className="flex items-center gap-2">
        <input checked={choice === 'applied'} disabled={review.state === 'applied'} name={group} onChange={() => select('applied')} type="radio" />
        已核对公开作品，确实采用了这项改动
      </label>
      <label className="flex items-center gap-2">
        <input checked={choice === 'skipped'} disabled={review.state === 'skipped'} name={group} onChange={() => select('skipped')} type="radio" />
        公开作品没有采用这项改动
      </label>
    </>}
    {decided && <label className="flex items-center gap-2">
      <input checked={choice === 'withdrawn'} name={group} onChange={() => select('withdrawn')} type="radio" />
      撤回本次判断
    </label>}
    {choice && <div className="flex flex-wrap items-center gap-2">
      <p className="basis-full">更改后原试验结论停止使用，保留作品和原始读数。</p>
      <Button onClick={() => void save()}>{choice === 'withdrawn' ? '确认撤回判断' : '保存采用情况'}</Button>
      <Button onClick={() => select(undefined)} variant="ghost">取消</Button>
    </div>}
  </fieldset>
}
