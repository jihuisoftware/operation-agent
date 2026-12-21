import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type ArticleChoice, openArticleResult } from './article-navigation'
import type { ArticleApi, ArticleResponse, SearchResults } from './article-reader'
import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'

interface Props {
  busy: boolean
  current: ArticleResponse
  guest: Guest
  recent: SearchResults
  api: ArticleApi
  task: (action: (page: LessonPage) => Promise<void>) => void
  update: (result: ArticleResponse, message: string) => void
}

export function ArticleResults({ busy, current, guest, recent, api, task, update }: Props) {
  const [selected, select] = useState<ArticleChoice>()
  const [closed, close] = useState(false)
  const { options } = recent

  if (closed || !options || options.revision !== current.revision || options.session !== current.session ||
    guest.getURL() !== options.snapshot.url) { return null }

  const origin = new URL(options.snapshot.url).origin

  function open(choice: ArticleChoice) {
    close(true)
    task(async page => {
      const result = await openArticleResult(page, recent, current, choice, api)
      update(result, '已打开所选文章。核对页面后，可以单独预览正文。')
    })
  }

  return <section aria-label="可打开的公开文章" className="space-y-2">
    <p>以下结果符合已验证的正文路径。分享和入库记录只核对网址。</p>
    {options.items.map(item => <div className="flex flex-wrap items-center gap-2" key={item.index}>
      <span className="break-all">{item.path}</span>
      {item.added && <span>本组新增</span>}
      {item.shares ? <span>手机分享 {item.shares} 次</span> : null}
      {item.saved && <span>已入库同址文章</span>}
      <Button disabled={busy} onClick={() => select(item)} size="sm" variant="outline">打开结果 {item.index + 1}</Button>
    </div>)}
    {selected && <ConfirmDialog confirmLabel="仅打开这一篇"
      description={origin + selected.path + '。将在当前窗口访问该网址，网站可能记录浏览。不会点击网页控件、预览正文或保存资料。'}
      dismissOnConfirm onClose={() => select(undefined)} onConfirm={() => open(selected)} open title="打开这篇公开文章？" />}
  </section>
}
