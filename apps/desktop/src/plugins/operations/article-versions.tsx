import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { ArticleApi, ArticleLesson, ArticleResponse, ArticleRule, ArticleVersion, Layout } from './article-reader'
import type { LessonPage } from './search-lesson-reader'

export const layouts: Record<Layout, string> = {
  article: '主区域内的唯一文章', main: '页面主区域', 'article-body': '文章页头和单独标记的正文区',
  'article-header': '文章页头和文章内的直属段落',
  'article-title-body': '文章标题和单独标记的正文区',
  'main-header': '主区域页头和主区域内的直属段落',
  'main-title-body': '主区域标题和单独标记的正文区',
  'main-header-body': '主区域页头和单独标记的正文区'
}

interface Props {
  api: ArticleApi
  busy: boolean
  revision: number
  state: ArticleLesson
  task: (action: (page: LessonPage) => Promise<void>) => Promise<void>
  update: (result: ArticleResponse, message: string, clear: boolean) => void
}

type Choice = { action: 'article_forget' } | { action: 'article_restore'; rule: ArticleRule }
  | { action: 'article_revert'; rule: ArticleRule; version: number }

function steps(rule: ArticleRule) {
  return '/' + rule.route + '/作品编号 · ' + layouts[rule.layout]
}

function status(row: ArticleVersion) {
  const progress = row.passes === 2 ? '已验证' : '试跑 ' + row.passes + '/2'

  return row.blocked ? progress + '，后因版式变化冻结' : progress
}

function heading(choice: Choice) {
  if (choice.action === 'article_forget') {return '删除正文规则及历史步骤？'}

  if (choice.action === 'article_restore') {return '恢复上一份已验证的正文步骤？'}

  return '回退到正文版本 ' + choice.version + '？'
}

export function ArticleVersions({ api, busy, revision, state, task, update }: Props) {
  const [history, setHistory] = useState<ArticleVersion[]>()
  const [confirm, setConfirm] = useState<Choice>()

  function toggle() {
    if (history) {
      setHistory(undefined)

      return
    }

    void task(async page => {
      const result = await api('article_history', { revision })

      page.assertCurrent()

      if (result.revision !== revision || !Array.isArray(result.article_history)) {
        throw new Error('正文历史版本已变化，请重新打开学习搜索')
      }

      setHistory(result.article_history)
    })
  }

  function manage(choice: Choice) {
    void task(async page => {
      const fields = choice.action === 'article_revert' ? { revision, version: choice.version } : { revision }
      const result = await api(choice.action, fields)

      page.assertCurrent()
      update(result, choice.action === 'article_forget'
        ? '已删除正文规则和历史步骤，保留搜索技能和已保存资料。'
        : '已恢复正文步骤。请重新搜索并试跑两次。', true)
    })
  }

  const previous = state.previous

  return <>
    {state.restored_from && <p>从正文版本 {state.restored_from} 回退</p>}
    {state.verified_at && <time dateTime={state.verified_at}>验证于 {new Date(state.verified_at).toLocaleString('zh-CN')}</time>}
    <div className="flex flex-wrap gap-2">
      {state.supports_history && (state.version ?? 1) > 1 && <Button aria-expanded={Boolean(history)} disabled={busy}
        onClick={toggle} size="sm" variant="outline">{history ? '收起正文历史' : '正文历史版本'}</Button>}
      {previous && <Button disabled={busy} onClick={() => setConfirm({ action: 'article_restore', rule: previous })}
        size="sm" variant="ghost">回退正文步骤</Button>}
      <Button disabled={busy} onClick={() => setConfirm({ action: 'article_forget' })} size="sm" variant="ghost">删除正文规则</Button>
    </div>
    {history && <section aria-label="正文历史步骤" className="max-h-60 space-y-2 overflow-y-auto">
      {!history.length && <p>还没有编号完整的历史记录。{previous && '旧版保留的上一步可用「回退正文步骤」恢复。'}</p>}
      {history.map(row => <div className="space-y-1" key={row.version}>
        <p>版本 {row.version} · {status(row)}{row.restored_from && ' · 来自版本 ' + row.restored_from}</p>
        <p className="break-all text-muted-foreground">{steps(row.rule)}</p>
        {row.verified_at && <time dateTime={row.verified_at}>验证于 {new Date(row.verified_at).toLocaleString('zh-CN')}</time>}
        {row.passes === 2 && <Button disabled={busy} onClick={() => setConfirm({
          action: 'article_revert', version: row.version, rule: row.rule
        })} size="sm" variant="outline">回退到正文版本 {row.version}</Button>}
      </div>)}
    </section>}
    {confirm && <ConfirmDialog confirmLabel={confirm.action === 'article_forget' ? '删除正文规则' : '恢复并重新验证'}
      description={confirm.action === 'article_forget'
        ? '本次搜索结果将失效，正文历史和本站手机文章线索将被清除。保留搜索步骤和已保存的网页资料。'
        : steps(confirm.rule) + '。将创建新版本，本次搜索结果和预览失效。请重新搜索，用两篇不同文章验证。'}
      dismissOnConfirm onClose={() => setConfirm(undefined)} onConfirm={() => manage(confirm)} open title={heading(confirm)} />}
  </>
}
