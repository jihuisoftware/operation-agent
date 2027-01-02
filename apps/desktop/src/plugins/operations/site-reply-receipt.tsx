import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useEffectEvent, useState } from 'react'

interface Props {
  ctx: PluginContext
  id: string
  receipt: string
  acknowledged: boolean
  refresh: () => void
}

const labels = {
  checking: '正在核对本次回复的本机批准记录…',
  recorded: '已记录本次批准。是否已回复，请查看原评论的核对进度。',
  conflict: '原评论或批准记录已变化，请核对最新进度，勿重复回复。',
  unconfirmed: '暂未找到本次批准记录，请先核对原评论，勿重复回复。',
  unavailable: '暂时无法读取批准记录，请恢复连接后再核对，勿重复回复。'
}

type State = keyof typeof labels

export function SiteReplyReceipt({ ctx, id, receipt, acknowledged, refresh }: Props) {
  const [state, setState] = useState<State>(acknowledged ? 'recorded' : 'checking')
  const [attempt, retry] = useState(0)
  const onRecorded = useEffectEvent(refresh)

  useEffect(() => {
    if (acknowledged) {return}

    let live = true
    const path = '/messages/' + encodeURIComponent(id) + '/approval-status?receipt=' + encodeURIComponent(receipt)

    void ctx.rest<{ state: string }>(path).then(result => {
      if (!live) {return}
      const value = result?.state

      if (value === 'recorded') {
        setState('recorded')
        onRecorded()
      } else {
        setState(value === 'unconfirmed' || value === 'conflict' ? value : 'unavailable')
      }
    }, () => {
      if (live) {setState('unavailable')}
    })

    return () => { live = false }
  }, [acknowledged, attempt, ctx, id, receipt])

  const unresolved = state !== 'checking' && state !== 'recorded'

  return <div className="flex flex-wrap items-center gap-2 text-sm">
    <p role={unresolved ? 'alert' : 'status'}>{labels[state]}</p>
    {unresolved && <Button onClick={() => {
      setState('checking')
      retry(n => n + 1)
    }} size="sm" variant="outline">只核对本次批准</Button>}
    {state !== 'checking' && <Button onClick={refresh} size="sm" variant="outline">重新读取核对进度</Button>}
  </div>
}
