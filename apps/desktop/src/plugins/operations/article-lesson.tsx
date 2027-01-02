import { Button } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useState } from 'react'

import { attributionWarning, bylineText } from './article-byline'
import { type ArticleApi, type ArticleMode, articlePath, type ArticleResponse, type Candidate, inspectArticle, type Preview, saveArticle, type SearchResults, supportedArticle } from './article-reader'
import { ArticleResults } from './article-results'
import { routeOfArticle } from './article-route'
import { adoptLayout, inspectLayout } from './article-teaching'
import { ArticleVersions, layouts } from './article-versions'
import { observationText } from './draft-observation'
import type { LessonPage } from './search-lesson-reader'
import type { Guest } from './types'
import { useSearchPage } from './use-search-page'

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

type Comparison = 'text' | 'byline'

interface PreviewProps {
  item: Preview
  busy: boolean
  topic: string
  comparable?: Comparison
  draftAvailable: boolean
  checkDraft: (item: Preview) => void
  compare: (item: Preview, fields?: boolean) => void
  save: (item: Preview) => void
  discard: () => void
}

function ArticlePreview({ item, busy, topic, comparable, draftAvailable, checkDraft, compare, save, discard }: PreviewProps) {
  return <div className="space-y-2">
    <h4 className="break-all font-medium">{item.title}</h4>
    <p className="max-h-36 overflow-auto whitespace-pre-wrap break-words">{item.text}</p>
    <p>预览暂留本机 90 秒。确认内容公开且可使用后，保存会占用 1 条采集额度，原文和网址可用于「{topic}」后续分析和模型写稿。</p>
    {draftAvailable && <>
      <p>可与当前账号在本站的填写记录核对。只重新读取本页的公开文字、署名和时间，核对时仅向后台传递文字与账号摘要及时间，不加入资料库。</p>
      <Button disabled={busy} onClick={() => checkDraft(item)} size="sm" variant="outline">核对网页草稿填写记录</Button>
    </>}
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
  const [draftAvailable, setDraftAvailable] = useState(false)
  const state = current.article

  const clear = useCallback(() => {
    setCandidate(undefined)
    setPreview(undefined)
  }, [])

  const visit = useSearchPage(guest, clear)

  useEffect(() => {
    if (!preview && !candidate) {return}
    const timeout = setTimeout(() => { setPreview(undefined); setCandidate(undefined) }, 90000)

    return () => clearTimeout(timeout)
  }, [preview, candidate])

  if (!state) {return null}

  if (!supportedArticle(state)) {
    return <p role="status">当前桌面和后台无法共同识别此正文版式。请换用配套版本后再核对，原规则仍保留。</p>
  }

  function inspect(mode: ArticleMode) {
    if (!recent) {return}

    void task(async page => {
      setCandidate(undefined)
      setPreview(undefined)

      const result = mode === 'teach'
        ? await inspectLayout(page, recent, current, api)
        : await inspectArticle(page, recent, mode, current, api)

      page.assertCurrent()
      setCandidate(result.candidate)
      setPreview(result.preview)
      setDraftAvailable(result.result.draft_available === true)
      setComparable(result.result.trial_available === true ? result.result.byline_available === true ? 'byline' : 'text' : undefined)
      update(result.result, !result.candidate && result.result.article?.blocked ? '停止读取，请重新示范正文。' : '')
    })
  }

  function accept(item: Preview | Candidate) {
    if (!recent) {return}
    const version = visit.current

    void task(async page => {
      const check = () => {
        if (version !== visit.current || page.signal?.aborted || articlePath(page, recent) !== item.path) {
          throw new Error('已离开原文，请重新核对资料库和当前页面')
        }
      }

      if ('preview' in item) {
        setPreview(undefined)
        const { result, recovered } = await saveArticle(current, recent, item, api, check)
        update(result, recovered ? '已核对原回执，文章已入库，未重复保存。' : '已保存到当前主题的资料库。')

        return
      }

      clear()
      const result = await adoptLayout(page, recent, current, api, item, check)
      update(result, '已确认正文步骤。请再打开两篇不同的文章，分别试跑。')
    })
  }

  function checkDraft(item: Preview) {
    if (!recent || !draftAvailable) {return}
    void task(async page => {
      setPreview(undefined)
      const {result} = await inspectArticle(page, recent, 'read', current, api, {...item,draft:true})
      page.assertCurrent()
      update(result, result.draft_check ? observationText(result.draft_check) : '正文版式已变化，请重新示范。')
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

  return (
    <section aria-label="学习读取公开正文" className="space-y-2 border-t pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>公开正文{state.rule && ' · 版本 ' + state.version}</strong>
        {state.rule && <span>{state.blocked ? '版式变化，读取已冻结' : state.passes === 2 ? '已验证，每次单独确认' : '试跑 ' + state.passes + '/2'}</span>}
      </div>
      {state.rule && <p>/{state.rule.route}/作品编号 · {layouts[state.rule.layout]} · 标题和纯文字段落</p>}
      {state.rule && <ArticleVersions api={api} busy={busy} key={current.session + ':' + current.revision}
        revision={current.revision} state={state} task={task} update={update} />}
      {!recent ? <p>请先「仅搜索一次」，再选择一条公开结果。</p> : <>
        {recent.options && <ArticleResults api={api} busy={busy} current={current} guest={guest} recent={recent}
          task={task} update={update} />}
        {recent.exactPath ? <p>请核对 {recent.exactPath}，5 分钟内可单独预览。请避开登录、私信和支付页面。</p>
          : <p>请在 5 分钟内打开本次搜索的公开文章。没有可选链接时请手动打开。示范与试跑仅检查版式和作品编号。请避开登录、私信、支付等页面。</p>}
        <div className="flex flex-wrap gap-2">
          {!recent.exactPath && <Button disabled={busy} onClick={() => inspect('teach')} size="sm" variant="outline">{state.rule ? '重新示范正文' : '识别当前文章'}</Button>}
          {state.rule && !state.blocked && !candidate && (
            <Button disabled={busy} onClick={() => inspect(state.passes === 2 ? 'read' : 'trial')} size="sm">
              {state.passes === 2 ? '仅预览当前正文' : '试跑当前文章'}
            </Button>
          )}
        </div>
        {candidate && (
          <div className="space-y-1">
            <p>识别到 {layouts[candidate.layout]}，路径 /{routeOfArticle(candidate.path)}/作品编号。</p>
            <p>确认时会再检查一次当前页的版式，不读取标题和正文。版式变化时保留原规则。保存后仍需用另外两篇文章试跑。</p>
            <Button disabled={busy} onClick={() => accept(candidate)} size="sm">确认正文步骤</Button>
            <Button disabled={busy} onClick={() => setCandidate(undefined)} size="sm" variant="ghost">放弃</Button>
          </div>
        )}
        {preview && <ArticlePreview busy={busy} checkDraft={checkDraft} comparable={comparable}
          compare={compare} discard={() => setPreview(undefined)} draftAvailable={draftAvailable}
          item={preview} save={accept} topic={topic} />}
      </>}
    </section>
  )
}
