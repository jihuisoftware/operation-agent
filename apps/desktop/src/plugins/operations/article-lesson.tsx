import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { attributionWarning, bylineText } from './article-byline'
import { type ArticleApi, type ArticleMode, articlePath, type ArticleResponse, type Candidate, inspectArticle, type Preview, type SearchResults, supportedArticle } from './article-reader'
import { routeOfArticle } from './article-route'
import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'

interface Props {
  busy: boolean
  current: ArticleResponse
  recent?: SearchResults
  api: ArticleApi
  guest: Guest
  topic: string
  task: (action: (page: LessonPage) => Promise<void>) => Promise<void>
  update: (result: ArticleResponse, message: string, clear?: boolean) => void
}

const layouts = { article: '主区域内的唯一文章', main: '页面主区域', 'article-body': '文章页头和单独标记的正文区' }

type Comparison = 'text' | 'byline'

interface PreviewProps {
  item: Preview
  busy: boolean
  topic: string
  comparable?: Comparison
  compare: (item: Preview, fields?: boolean) => void
  save: (item: Preview) => void
  discard: () => void
}

function ArticlePreview({ item, busy, topic, comparable, compare, save, discard }: PreviewProps) {
  return <div className="space-y-2">
    <h4 className="break-all font-medium">{item.title}</h4>
    <p className="max-h-36 overflow-auto whitespace-pre-wrap break-words">{item.text}</p>
    <p>预览暂留本机 90 秒。确认内容公开且可使用后，保存会占用 1 条采集额度，原文和网址可用于「{topic}」后续分析和模型写稿。</p>
    {comparable && <>
      <p>本主题有一份样稿登记了这个网址。核对仅记录结果和时间，不加入资料库。如需入库请重新预览。</p>
      <Button disabled={busy} onClick={() => compare(item)} size="sm" variant="outline">与已登记样稿核对</Button>
      {comparable === 'byline' && <>
        <p>也可以重新读取当前页，用公开作者链接的标识摘要和带时区的发布时间核对登记信息。不会打开作者主页。</p>
        <Button disabled={busy} onClick={() => compare(item, true)} size="sm" variant="outline">同时核对公开署名和日期</Button>
      </>}
    </>}
    <Button disabled={busy} onClick={() => save(item)} size="sm">确认公开并加入资料库</Button>
    <Button disabled={busy} onClick={discard} size="sm" variant="ghost">丢弃预览</Button>
  </div>
}

export function ArticleLessonPanel({ busy, current, recent, api, guest, task, topic, update }: Props) {
  const [candidate, setCandidate] = useState<Candidate>()
  const [preview, setPreview] = useState<Preview>()
  const [comparable, setComparable] = useState<Comparison>()
  const [confirm, setConfirm] = useState<'forget' | 'restore'>()
  const state = current.article

  useEffect(() => {
    const clear = () => {
      setCandidate(undefined)
      setPreview(undefined)
    }

    const events = ['did-start-navigation', 'did-navigate-in-page']

    for (const event of events) {guest.addEventListener(event, clear)}

    return () => {
      for (const event of events) {guest.removeEventListener(event, clear)}
    }
  }, [guest])

  useEffect(() => {
    if (!preview && !candidate) {return}
    const timeout = setTimeout(() => { setPreview(undefined); setCandidate(undefined) }, 90000)

    return () => clearTimeout(timeout)
  }, [preview, candidate])

  if (!supportedArticle(state)) {return null}

  function inspect(mode: ArticleMode) {
    if (!recent) {return}

    void task(async page => {
      setCandidate(undefined)
      setPreview(undefined)
      const result = await inspectArticle(page, recent, mode, current, api)
      page.assertCurrent()
      setCandidate(result.candidate)
      setPreview(result.preview)
      setComparable(result.result.trial_available === true ? result.result.byline_available === true ? 'byline' : 'text' : undefined)
      update(result.result, result.result.article?.blocked ? '停止读取，请重新示范正文。' : '')
    })
  }

  function accept(item: Preview | Candidate) {
    if (!recent) {return}

    void task(async page => {
      const saving = 'preview' in item

      if (articlePath(page, recent) !== item.path) {throw new Error('已离开原文，请重新确认')}

      const result = await api(saving ? 'article_save' : 'article_adopt', {
        revision: current.revision, search: recent.search, ...item
      })

      page.assertCurrent()
      setCandidate(undefined)
      setPreview(undefined)
      update(result, saving ? '已保存到当前主题的资料库。' : '已确认正文步骤。请再打开两篇不同的文章，分别试跑。')
    })
  }

  function compare(item: Preview, fields = false) {
    if (!recent || !comparable || (fields && comparable !== 'byline')) {return}

    void task(async page => {
      setPreview(undefined)

      if (articlePath(page, recent) !== item.path) {throw new Error('已离开原文，请重新预览')}

      const result = fields ? (await inspectArticle(page, recent, 'read', current, api, item)).result : await api('article_compare', {
        revision: current.revision, search: recent.search, path: item.path, preview: item.preview
      })

      page.assertCurrent()

      if (result.article?.blocked) {
        update(result, '正文版式已变化，核对已停止，请重新示范正文。')

        return
      }

      const state = result.web_check?.state

      if (!result.web_check || (state !== 'same' && state !== 'different')) {throw new Error('核对结果未确认，请在试运营样稿查看')}
      const outcome = state === 'same' ? '本次预览的标题和正文与登记样稿一致。' : '本次预览文字与登记样稿有差异，请核对原文，勿重复发布。'
      update(result, outcome + bylineText(result.web_check) + attributionWarning(result.web_check))
    })
  }

  function manage() {
    const restore = confirm === 'restore'

    void task(async page => {
      const result = await api(restore ? 'article_restore' : 'article_forget', { revision: current.revision })
      page.assertCurrent()
      update(result, restore ? '已恢复正文步骤。请重新搜索并试跑两次。' : '已删除正文规则，保留搜索技能和已保存资料。', true)
    })
  }

  return (
    <section aria-label="学习读取公开正文" className="space-y-2 border-t pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>公开正文{state.rule && ' · 版本 ' + state.version}</strong>
        {state.rule && <span>{state.blocked ? '版式变化，读取已冻结' : state.passes === 2 ? '已验证，每次单独确认' : '试跑 ' + state.passes + '/2'}</span>}
        {state.previous && <Button disabled={busy} onClick={() => setConfirm('restore')} size="sm" variant="ghost">回退正文步骤</Button>}
        {state.rule && <Button disabled={busy} onClick={() => setConfirm('forget')} size="sm" variant="ghost">删除正文规则</Button>}
      </div>
      {state.rule && <p>/{state.rule.route}/作品编号 · {layouts[state.rule.layout]} · 标题和纯文字段落</p>}
      {!recent ? <p>请先「仅搜索一次」，再手动打开一条公开结果。</p> : <>
        <p>请在 5 分钟内手动打开本次搜索的公开文章。示范与试跑仅检查版式和作品编号。请避开登录、私信、支付等页面。</p>
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy} onClick={() => inspect('teach')} size="sm" variant="outline">{state.rule ? '重新示范正文' : '识别当前文章'}</Button>
          {state.rule && !state.blocked && !candidate && (
            <Button disabled={busy} onClick={() => inspect(state.passes === 2 ? 'read' : 'trial')} size="sm">
              {state.passes === 2 ? '仅预览当前正文' : '试跑当前文章'}
            </Button>
          )}
        </div>
        {candidate && (
          <div className="space-y-1">
            <p>识别到 {layouts[candidate.layout]}，路径 /{routeOfArticle(candidate.path)}/作品编号。确认后要用另外两篇文章验证。</p>
            <Button disabled={busy} onClick={() => accept(candidate)} size="sm">确认正文步骤</Button>
            <Button disabled={busy} onClick={() => setCandidate(undefined)} size="sm" variant="ghost">放弃</Button>
          </div>
        )}
        {preview && <ArticlePreview busy={busy} comparable={comparable} compare={compare} discard={() => setPreview(undefined)}
          item={preview} save={accept} topic={topic} />}
      </>}
      {confirm && <ConfirmDialog confirmLabel={confirm === 'restore' ? '恢复并重新验证' : '删除正文规则'}
        description="保留搜索步骤和已经保存的资料。本次搜索结果将失效，正文需要重新验证。"
        dismissOnConfirm onClose={() => setConfirm(undefined)} onConfirm={manage} open
        title={confirm === 'restore' ? '恢复上一份已验证的正文步骤？' : '删除正文规则及历史步骤？'} />}
    </section>
  )
}
