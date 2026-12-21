import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useState } from 'react'

import { openListedArticle, type OpenOptions } from './article-navigation'
import type { ArticleApi, ArticleResponse, SearchResults } from './article-reader'
import { articleKey, articleRoutes } from './article-route'
import type { LessonPage, SearchRule } from './search-lesson-reader'
import type { Guest } from './types'

interface Entry {
  path: string
  at: string
}

interface List {
  group: string
  revision: number
  session?: string
  entries: Entry[]
}

export function useReadingList(current?: ArticleResponse) {
  const [list, setList] = useState<List>()
  const booking = current?.timing?.booking
  const group = booking?.list_group
  const expires = booking?.list_expires
  const clear = useCallback(() => setList(undefined), [])
  const revision = current?.revision
  const session = current?.session

  useEffect(() => {
    if (!group || !expires || expires * 1000 <= Date.now()) {
      clear()

      return
    }

    setList(previous => previous?.group === group && previous.session === session &&
      previous.revision === revision ? previous : undefined)
    const timeout = setTimeout(clear, expires * 1000 - Date.now())

    return () => clearTimeout(timeout)
  }, [group, expires, revision, session, clear])

  function remember(result: ArticleResponse, options: OpenOptions | undefined, ids: string[]) {
    const batch = result.timing?.booking?.list_group

    if (!batch) {return}
    setList(previous => {
      const entries = new Map<string, Entry>()

      if (previous?.group === batch && previous.revision === result.revision && previous.session === result.session) {
        for (const row of previous.entries) {
          const key = articleKey(articleRoutes, row.path)

          if (key && !ids.includes(key)) {entries.set(row.path, row)}
        }
      }

      for (const row of options?.items ?? []) {
        if (row.listedAt) { entries.set(row.path, { path:row.path, at:row.listedAt }) }
        else { entries.delete(row.path) }
      }

      return {group:batch, revision: result.revision, session:result.session, entries:[...entries.values()]}
    })
  }

  const latest = booking?.completed?.at(-1)?.at

  const visible = list && list.group === group && current?.session === list.session && current?.revision === list.revision &&
    (booking?.state === 'success' || booking?.state === 'cancelled')

  function consume(at: string) {
    setList(value => value && { ...value, entries: value.entries.filter(row => row.at !== at) })
  }

  return { remember, clear, consume, entries: visible ? list.entries.filter(row => row.at !== latest) : [] }
}

interface Props {
  api: ArticleApi
  current: ArticleResponse
  rule: SearchRule
  origin: string
  guest: Guest
  task: (action: (page: LessonPage) => Promise<void>) => void
  list: ReturnType<typeof useReadingList>
  busy: boolean
  update: (recent?: SearchResults) => void
}

export function ReadingList({api, current, rule, origin, guest, task, list, busy, update}: Props) {
  const [selected, select] = useState<{entry:Entry; from:string}>()
  const batch = current.timing?.booking?.list_group

  useEffect(() => {
    const close = () => select(undefined)
    const events = ['did-start-navigation', 'did-navigate-in-page']

    for (const event of events) {guest.addEventListener(event, close)}

    return () => {
      for (const event of events) {guest.removeEventListener(event, close)}
    }
  }, [guest])

  if (!batch || !list.entries.length) {return null}

  function open(entry: Entry, from: string) {
    if (!batch || !list.entries.includes(entry)) {return}
    task(async page => {
      const fresh = await openListedArticle(page, current, api, rule, batch, entry.path, entry.at, from,
        () => list.consume(entry.at))

      page.assertCurrent()
      update(fresh)
    })
  }

  function discard() {
    task(async page => {
      const result = await api('article_list_clear', {revision:current.revision,batch})
      page.assertCurrent()

      if (!result.cleared) {throw new Error('清空未确认，请收起教学面板。')}
      list.clear()
      update()
    })
  }

  return <section aria-label="本组待读" className="space-y-2">
    <p className="font-medium">本组待读 · 早先时段的公开链接</p>
    <p>请在原搜索页选择。每个时段只可打开一篇，网页可能已变化。切换网站、重新搜索或收起教学会清空。</p>
    <div className="max-h-48 space-y-1 overflow-auto">
      {list.entries.map(entry => <div className="flex flex-wrap items-center gap-2" key={entry.path}>
        <span className="break-all">{entry.at} · {entry.path}</span>
        <Button disabled={busy} onClick={() => select({entry,from:guest.getURL()})} size="sm" variant="outline">核对待读网址</Button>
      </div>)}
    </div>
    <Button disabled={busy} onClick={discard} size="sm" variant="ghost">清空待读</Button>
    {selected && list.entries.includes(selected.entry) && <ConfirmDialog confirmLabel="确认只打开这篇"
      description={origin + selected.entry.path + '。这是 ' + selected.entry.at +
        ' 的公开结果，可能已不在当前列表。网站会收到访问请求。本次不会读取正文或保存资料。'}
      dismissOnConfirm onClose={() => select(undefined)} onConfirm={() => open(selected.entry, selected.from)}
      open title="打开早先时段的文章？" />}
  </section>
}
