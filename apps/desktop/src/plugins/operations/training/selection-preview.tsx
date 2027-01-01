import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { backToSources, backToTopics } from './selection'
import type { Catalog, ExerciseCard, Room, TrialSource } from './types'

export function sourceRequest(data: Catalog, ids: string[]) {
  const chosen = new Set(ids)
  const current = data.sources.filter(row => chosen.has(row.id))

  if (!data.selection && current.every(item => !item.signature)) {
    return { sources:ids }
  }

  return { sources:ids, source_editions:Object.fromEntries(current.map(item => [item.id, item.signature])) }
}

interface Props {
  selection: TrialSource[]
  proposal?: string
  card?: ExerciseCard
  ids: string[]
  remove: (id: string) => void
}

export function CardSummary({ card }: { card: ExerciseCard }) {
  return <section aria-label="本篇创作卡" className="space-y-1 break-words rounded-lg border p-3 text-sm">
    <strong>小红书 · {card.scene}{card.limit > 0 && ' · 最多 ' + card.limit + ' 字'}</strong>
    <p>{card.intent} · {card.focus}</p>
    {card.form && <p>{card.form} · {card.division}</p>}
    {card.observation && <p>本人确认 · {card.observation}</p>}
    {card.asset_id && <p>送审须使用本篇确认的实拍图。</p>}
    {card.primary_id && <p>同行主参考只借鉴写法，不作为本人经历或事实依据。</p>}
  </section>
}

export function SelectionPreview({ selection, ids, remove, proposal, card }: Props) {
  const used = selection.filter(row => ids.includes(row.id))

  return <section aria-label={proposal ? '选题试写依据' : '从素材库带入的资料'} className="space-y-2 rounded-lg border p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-medium">{proposal ? '从选题管理带入' : '从素材库带入'} · {used.length} 条</h3>
      {proposal ? <Button onClick={backToTopics} size="sm" variant="link">返回选题管理</Button> :
        <Button onClick={backToSources} size="sm" variant="link">返回来源素材库</Button>}
    </div>
    {proposal && <p className="break-words text-xs">原候选 · {proposal}。编辑试写要求不会改变正式选题。</p>}
    {card && <CardSummary card={card} />}
    <p className="text-xs text-muted-foreground">{card
      ? '试写时会发送创作要求、已确认的观察、写法提示和事实资料节选。不会发送实拍图片或同行原文。'
      : '试写时会把所选标题、日期和正文节选发送给已配置的模型。展开可核对本次使用的文字。'}</p>
    <div className="max-h-64 divide-y overflow-auto">
      {used.map(item => <div className="flex items-start gap-2 py-2" key={item.id}>
        <Excerpt item={item} />
        {!card && <Button aria-label={'移除试写资料 ' + item.title} onClick={() => remove(item.id)} size="sm" variant="ghost">移除</Button>}
      </div>)}
    </div>
    {!used.length && <p className="text-xs">已移除带入的资料，可在下方重新选择。</p>}
  </section>
}

export function Excerpt({ item }: { item: Omit<TrialSource, 'signature'> }) {
  return <details className="min-w-0 flex-1">
    <summary className="break-words">
      {item.title}
      <span className="block text-xs text-muted-foreground">
        {item.site && item.site + ' · '}{item.day ? item.day + ' 采集' : '采集日未知'} · {item.role === 'inspiration'
          ? '写法参考，不引用原文' : (item.role === 'fact' ? '事实资料 · ' : '') + (item.shortened ? '前 1,600 字' : '完整正文')}
      </span>
    </summary>
    {item.published_at && <p className="mt-2 text-xs text-muted-foreground">发布时间 · {item.published_at}</p>}
    <p className="mt-2 whitespace-pre-wrap break-words leading-relaxed">{item.excerpt}</p>
  </details>
}

interface EvidenceProps {
  id: string
  links: Record<string,string>
  room: Room
}

export function TrainingEvidence({ id, links, room }: EvidenceProps) {
  const [items, setItems] = useState<TrialSource[]>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const count = Object.keys(links).length

  if (!count) {return null}

  async function load() {
    if (loading) {return}
    setLoading(true)
    setError('')
    setItems(undefined)

    try {
      const rows = await room.evidence(id)

      if (rows.length !== count || rows.some(row => links[row.id] !== row.signature)) {
        throw Error('资料版本不匹配')
      }

      setItems(rows)
    } catch {
      setError('无法核对本版依据，请刷新训练室并检查原稿和资料是否仍可用。')
    } finally {
      setLoading(false)
    }
  }

  return <div className="space-y-2">
    <Button disabled={loading} onClick={() => void load()} size="sm" variant="outline">
      {loading ? '正在核对…' : '核对本版资料 · ' + count + ' 条'}
    </Button>
    {error && <p role="alert">{error}</p>}
    {items && <section aria-label="本版资料依据" className="space-y-2 rounded-lg border p-3">
      <div className="flex items-center justify-between">
        <h3 className="font-medium">本版资料依据</h3>
        <Button onClick={() => setItems(undefined)} size="sm" variant="ghost">收起</Button>
      </div>
      <p className="text-xs text-muted-foreground">已核对引用版本。展开查看原文节选，送审时会再次核对。</p>
      {items.map(item => <Excerpt item={item} key={item.id} />)}
    </section>}
  </div>
}
