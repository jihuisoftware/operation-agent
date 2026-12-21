import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'

export interface SearchMaterial {
  id: string
  day: string
  title: string
  url: string
  excerpt: string
  selected: boolean
  times: string[]
  shares: number
  review: string
}

interface Props {
  id: string
  revision: number
  busy: boolean
  guest: Guest
  api: (action: string, fields: Record<string, unknown>) => Promise<{revision: number; materials?: SearchMaterial[]}>
  task: (action: (page: LessonPage) => Promise<void>) => void
}

function description(item: SearchMaterial) {
  const version = item.day + ' 保存的《' + item.title + '》。'

  return version + (item.selected
    ? '移除当前主题的长期复用标记。原资料和已引用的内容会保留，当天资料仍可参与选题。'
    : '后续研读、选题和写稿可跨天使用这个版本，内容可能发给配置的模型。不会重新访问网站。')
}

export function SearchMaterials({ id, revision, busy, guest, api, task }: Props) {
  const [items, setItems] = useState<SearchMaterial[]>()
  const [selected, select] = useState<SearchMaterial>()
  const active = useRef<symbol | undefined>(undefined)
  const invalidate = useCallback(() => { active.current = undefined }, [])

  useEffect(() => {
    const events = ['did-start-navigation', 'did-navigate-in-page']

    const clear = () => {
      invalidate()
      setItems(undefined)
      select(undefined)
    }

    for (const event of events) {guest.addEventListener(event, clear)}

    return () => {
      invalidate()

      for (const event of events) {guest.removeEventListener(event, clear)}
    }
  }, [guest, invalidate])

  function request(item?: SearchMaterial) {
    if (busy || (item && !items?.includes(item))) {return}
    const key = Symbol()
    active.current = key
    select(undefined)
    setItems(undefined)
    task(async page => {
      const response = item
        ? await api('schedule_pin', {id, revision, source:item.id, review:item.review, enabled:!item.selected})
        : await api('schedule_sources', {id, revision})

      page.assertCurrent()

      if (key !== active.current) {return}

      if (response.revision !== revision || !Array.isArray(response.materials) ||
        (item && !response.materials.some(row => row.id === item.id && row.selected === !item.selected))) {
        throw new Error('复用状态未确认，请重新查看本组资料。')
      }

      setItems(response.materials)
    })
  }

  return <section aria-label="本组同址资料" className="space-y-2">
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={() => request()} size="sm" variant="outline">
        {items ? '刷新本组资料' : '查看本组已入库资料'}
      </Button>
      {items && <Button disabled={busy} onClick={() => setItems(undefined)} size="sm" variant="ghost">收起资料</Button>}
    </div>
    {items?.length === 0 && <p role="status">对应的资料版本已不可用，请到来源素材库核对。</p>}
    {items && items.length > 0 && <>
      <p>仅显示搜索时已入库的同址资料，未重新读取网页。请核对保存日期和原文片段。</p>
      <div className="max-h-72 space-y-3 overflow-auto">
        {items.map(item => <div className="space-y-1" key={item.id}>
          <strong className="break-all">{item.title}</strong>
          <p>命中时段 {item.times.join('、')}{item.shares > 0 && ' · 手机分享 ' + item.shares + ' 次'}</p>
          <p className="break-all text-muted-foreground">{item.day} 保存 · {item.url}</p>
          <p className="whitespace-pre-wrap break-words">{item.excerpt}</p>
          <Button disabled={busy} onClick={() => select(item)} size="sm" variant="outline">
            {item.selected ? '取消长期复用' : '加入长期素材'}
          </Button>
        </div>)}
      </div>
    </>}
    {selected && <ConfirmDialog confirmLabel={selected.selected ? '确认移除复用标记' : '确认长期复用'}
      description={description(selected)} dismissOnConfirm onClose={() => select(undefined)}
      onConfirm={() => request(selected)} open title={selected.selected ? '取消长期复用？' : '将保存版本加入长期素材？'} />}
  </section>
}
