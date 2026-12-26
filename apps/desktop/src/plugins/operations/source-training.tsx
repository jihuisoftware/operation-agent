import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { Source } from './source-detail'
import { expired, openTraining, type PickedSource } from './training/selection'
import type { OperationScope } from './workspace-state'

export interface SelectionOffer extends OperationScope {
  context: string
  tickets: Record<string, string>
}

interface Card extends PickedSource {
  title: string
  context: string
}

export function useTrainingSelection(offer: SelectionOffer | undefined) {
  const [enabled, setEnabled] = useState(false)
  const [cards, setCards] = useState<Card[]>([])
  const [error, setError] = useState('')
  const selected = enabled && offer ? cards.filter(card => card.context === offer.context) : []
  const remove = (id: string) => setCards(selected.filter(card => card.id !== id))

  function toggle() {
    setError('')
    setCards([])
    setEnabled(!enabled)
  }

  function control(item: Source) {
    if (!enabled || !offer) {return null}
    const ticket = offer.tickets[item.id]
    const checked = selected.some(card => card.id === item.id)
    const allowed = typeof ticket === 'string' && ticket.length > 0
    const title = item.title || item.url || '未命名来源'

    return <label className="flex items-center gap-2 text-sm">
      <input aria-label={'试写选材 ' + title} checked={checked} disabled={!checked && (!allowed || selected.length >= 10)}
        onChange={() => {
          setError('')

          if (checked) {remove(item.id)}
          else if (allowed) {setCards([...selected, {context:offer.context, id:item.id, ticket, title}])}
        }} type="checkbox" />
      {allowed ? '选作试写资料' : '仅完整且可用的公开资料可试写'}
    </label>
  }

  function open() {
    if (offer && !openTraining(offer, selected)) {setError(expired)}
  }

  const toolbar = enabled && (
    <section aria-label="本次试写选材" className="space-y-2 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-3">
        <strong>本次试写选材 · {selected.length}/10</strong>
        <Button disabled={!selected.length} onClick={open} size="sm">带入训练室</Button>
        <Button disabled={!cards.length} onClick={() => setCards([])} size="sm" variant="ghost">清空选材</Button>
      </div>
      <p className="text-xs text-muted-foreground">可跨页和搜索选择。仅在训练室点试写后才会调用模型，选材不会加入长期素材。</p>
      {offer && cards.length !== selected.length && <p role="alert">主题或计划已变化，请重新选材。</p>}
      {error && <p role="alert">{error}</p>}
      <div className="flex flex-wrap gap-2">
        {selected.map(card => <Button aria-label={'移除 ' + card.title} className="max-w-full" key={card.id}
          onClick={() => remove(card.id)} size="sm" variant="outline">
          <span className="truncate">{card.title}</span> ×
        </Button>)}
      </div>
    </section>
  )

  return { enabled, toolbar, control, toggle }
}
