import { Button, ConfirmDialog, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { ArticleLessonPanel } from './article-lesson'
import { articleLinksEnabled, choicesFromSearch } from './article-navigation'
import type { ArticleResponse } from './article-reader'
import type { LoginOwner } from './login-state'
import { discoverEntries, probeEntry, sameEntry } from './search-discovery'
import { type DiscoveryProps, LessonKeyword, SearchDiscoveryPanel } from './search-discovery-panel'
import { searchRoute } from './search-form'
import { authorizedPage, demonstrateSearch, driftLabels, type LessonPage, type LinkSnapshot, replaySearch, resultLayouts, SearchDrift, type SearchEntry, SearchInterrupted, type SearchPermit, type SearchRule, SearchSections, validateRule, validKeyword } from './search-lesson-reader'
import { releaseBeforeChoice, SectionChoices, useSearchSample } from './search-lesson-sections'
import { describeRule, PreviousVersions, type SavedVersion } from './search-lesson-versions'
import { ReadingList, useReadingList } from './search-reading'
import { type ScheduledSearch, SearchSchedule } from './search-schedule'
import type { Guest } from './types'
import { useSearchResults } from './use-search-page'
import { $workspaces, type ManualPlatform, type OperationScope, ownerKey, scopePath } from './workspace-state'

interface LessonProps {
  ctx: PluginContext
  owner: LoginOwner
  worker: string
  page: ManualPlatform
  guest: Guest
}

interface Session extends LessonProps {
  scope: OperationScope
  epoch: number
  topic: string
}

interface Lesson extends SearchPermit, ArticleResponse {
  ticket?: string
  rule: SearchRule | null
  origin: string
  passes: number
  track_stop?: boolean
  entry?: SearchEntry
  suggestion?: Awaited<ReturnType<typeof demonstrateSearch>>
  restored_from?: number
  history?: SavedVersion[]
}

type Change = 'status' | 'history' | 'save' | 'replace' | 'restore' | 'disable'

interface Work {
  controller: AbortController
  reason?: 'paused' | 'unknown' | 'failed' | 'blocked'
  cancel?: () => void
}

export function SearchLesson(props: LessonProps) {
  const state = useValue($workspaces)[ownerKey(props.owner)]
  const scope = state?.selected
  const topic = state?.catalog?.topics.find(t => t.id === scope?.topic_id && t.business_id === scope.business_id && !t.archived)
  const epoch = state?.catalog?.run_epoch

  if (!scope || !topic || epoch === undefined || state.catalog?.current_business_id !== scope.business_id ||
    !props.page.url.startsWith('https://')) { return null }

  return <Panel {...props} epoch={epoch} key={JSON.stringify([props.owner, scope, epoch, props.worker, props.page.id, props.page.url])}
    scope={scope} topic={topic.name} />
}

function stop(work: Work | null, reason: 'paused' | 'unknown' = 'unknown') {
  if (!work) { return }
  work.reason = reason
  work.controller.abort()
  work.cancel?.()
}

function lessonLabel(lesson: Lesson) {
  if (!lesson.rule) { return '搜索示范' }
  const version = `版本 ${lesson.version ?? 1}`

  if (lesson.paused) { return version + ' · 已停用' }

  if (lesson.blocked) { return version }

  return version + (lesson.passes === 2 ? ' · 搜索已验证' : ` · 试跑已通过 ${lesson.passes}/2 次`)
}

interface HeadingProps {
  lesson: Lesson
  topic: string
  origin: string
  locked: boolean
  pause: () => void
  change: (action: Change) => void
}

function LessonHeading({ lesson, topic, origin, locked, pause, change }: HeadingProps) {
  return <div className="flex flex-wrap items-center gap-2">
    <strong>{lessonLabel(lesson)} · {topic}</strong>
    <span className="break-all">{origin}</span>
    <Button onClick={pause} size="sm" variant="ghost">{lesson.rule ? '暂停并收起' : '丢弃示范'}</Button>
    {!lesson.paused && (lesson.version ?? 1) > 1 && <Button disabled={locked} onClick={() => change('history')} size="sm" variant="ghost">历史版本</Button>}
    {lesson.rule && <DeleteLesson busy={locked} onDelete={() => change('disable')} topic={topic} />}
  </div>
}

function Panel({ ctx, owner, page, guest, worker, scope, epoch, topic }: Session) {
  const [lesson, setLesson] = useState<Lesson>()
  const reading = useReadingList(lesson)
  const { recent, setRecent, page: resultPage } = useSearchResults(guest)
  const { sample, setSample, offer, discard, inspect, request } = useSearchSample(guest)
  const [word, setWord] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const active = useRef<Work | null>(null)
  const origin = new URL(page.url).origin

  const cancelActive = useCallback((reason: 'paused' | 'unknown' = 'unknown') => {
    const work = active.current
    active.current = null
    stop(work, reason)
  }, [])

  const pause = useCallback((reason: 'paused' | 'unknown') => {
    cancelActive(reason)
    setBusy(false)
    setLesson(undefined)
    setRecent(undefined)
    discard()
    setWord('')
    setError('')
    setMessage('')
  }, [cancelActive, discard, setRecent])

  useEffect(() => {
    const hidden = () => { if (document.hidden) { pause('unknown') } }
    document.addEventListener('visibilitychange', hidden)

    return () => {
      document.removeEventListener('visibilitychange', hidden)
      cancelActive()
    }
  }, [cancelActive, pause])

  const api = async (action: string, fields: Record<string, unknown> = {}) => {
    const confirmation = action.startsWith('article_') || action.startsWith('schedule_') ||
      ['begin', 'probe', 'save', 'replace', 'restore'].includes(action)

    if (confirmation && !lesson?.session) { throw new Error('请更新运营后端并重新打开学习搜索') }

    const result = await ctx.rest<Lesson>(scopePath('/workspaces/search-lesson', scope), {
      owner, method: 'POST', timeoutMs: 5000,
      body: { action, site: page.id, worker, epoch, account: owner.account_id, ...fields,
        ...(confirmation ? { session: lesson?.session } : {}) }
    })

    if (result.origin !== origin) { throw new Error('平台地址已变化，请重新打开') }

    if (confirmation && result.session !== lesson?.session) { throw new Error('学习窗口已切换，请重新打开学习搜索') }

    if (result.rule) { validateRule(result.rule) }

    for (const prior of result.history ?? []) { validateRule(prior.rule) }

    return result
  }

  async function task(action: (reader: LessonPage, work: Work) => Promise<void>) {
    if (active.current) { return }
    const work: Work = { controller: new AbortController() }
    active.current = work
    setBusy(true)
    setError('')
    setMessage('')

    const assertCurrent = () => {
      const key = ownerKey(owner)
      const state = $workspaces.get()[key]

      if (active.current !== work || work.controller.signal.aborted || !guest.isConnected || document.hidden ||
        ownerKey(host.state.requestOwner.get()) !== key || host.state.gateway.get() !== 'open' ||
        state?.selected?.topic_id !== scope.topic_id || state.selected.business_id !== scope.business_id ||
        state.catalog?.current_business_id !== scope.business_id || state.catalog.run_epoch !== epoch ||
        !state.catalog.accounts.some(a => a.id === owner.account_id &&
          a.manual_platforms?.some(p => !p.needs_home_confirmation && p.id === page.id && p.url === page.url))) {
        throw new Error('页面或主题已切换，本次学习已停止')
      }
    }

    const deadline = setTimeout(() => {
      if (active.current !== work) { return }
      stop(work)
      active.current = null
      setBusy(false)
      setError('页面等待超时，已停止。请核对当前网页后再试。')
    }, 20000)

    try {
      assertCurrent()
      await action({ origin, site: page.id, guest, assertCurrent, signal: work.controller.signal }, work)
    } catch (reason) {
      if (active.current !== work) { return }

      if (reason instanceof SearchSections) {
        setRecent(undefined)
        request(reason)
      } else { setError(reason instanceof Error ? reason.message : '学习失败，请检查页面后重试') }
    } finally {
      clearTimeout(deadline)

      if (active.current === work) {
        active.current = null
        setBusy(false)
      }
    }
  }

  function change(action: Change, version?: number) {
    void task(async reader => {
      if (sample && (action === 'save' || action === 'replace')) {
        await recheck(reader)
        await inspect(reader, sample.rule.layout)
      }

      const data = action === 'status' || action === 'history' ? {} : {
        revision: lesson!.revision,
        ...(action === 'save' || action === 'replace' ? { rule: sample!.rule } : {}),
        ...(action === 'restore' ? { version } : {})
      }

      const result = await api(action, data)
      reader.assertCurrent()
      setLesson(action === 'disable' ? undefined : result)
      setRecent(undefined)
      discard()
      setWord('')

      if (action === 'disable') { setMessage('规则已删除，可以继续手动浏览。') }
    })
  }

  async function recheck(reader: LessonPage) {
    const latest = await api('status')
    reader.assertCurrent()

    if (latest.revision !== lesson?.revision || latest.session !== lesson?.session) {
      discard()
      setLesson(undefined)
      setRecent(undefined)
      setWord('')
      throw new Error('规则或学习窗口已变化，请重新打开学习搜索')
    }
  }

  const scan: DiscoveryProps['scan'] = ready => {
    void task(async reader => {
      await recheck(reader)
      const found = await discoverEntries(reader)
      reader.assertCurrent()
      ready(found)
    })
  }

  function hold(work: Work, attempt: string, revision: number, track = false) {
    work.cancel = () => {
      work.cancel = undefined
      const detail = track ? { reason: work.reason ?? 'unknown' } : {}
      void api('cancel', { revision, attempt, ...detail }).catch(() => { /* bounded lease expires independently */ })
    }
  }

  const probe: DiscoveryProps['probe'] = (found, entry, keyword, checkHome) => {
    if (!lesson || lesson.paused || (lesson.rule && !lesson.blocked) || !validKeyword(keyword)) { return }
    const { revision } = lesson
    const repair = lesson.blocked ? lesson.version : undefined
    void task(async (reader, work) => {
      const permit = await api('probe', { revision, entry, keyword, guard_version: 1,
        ...(repair === undefined ? {} : { repair_version: repair }) })

      const attempt = permit.attempt

      if (!attempt) { throw new Error('未取得本次探索许可') }
      hold(work, attempt, revision)

      try {
        reader.assertCurrent()

        if (permit.revision !== revision || permit.blocked !== lesson.blocked || !permit.entry || !sameEntry(permit.entry, entry)) {
          throw new Error('搜索入口已变化，请重新查找')
        }

        const result = await probeEntry(authorizedPage(reader, permit, api, repair), found, entry, keyword, checkHome).catch(async error => {
          if (error instanceof SearchSections && work.cancel) {
            work.cancel = undefined
            await releaseBeforeChoice(guest, async () => {
              const released = await api('cancel', { revision, attempt })
              reader.assertCurrent()

              if (released.revision !== revision) {
                throw new Error('学习窗口或规则已变化，请重新打开学习搜索')
              }

              // Cancellation can finish after a disconnect, so its receipt
              // has no session. Require a fresh binding before offering choices.
              await recheck(reader)
            })
          }

          throw error
        })

        reader.assertCurrent()
        const reply = await releaseBeforeChoice(guest, () => api('suggest', { revision, attempt, ...result }))
        work.cancel = undefined
        reader.assertCurrent()

        if (reply.revision !== revision || reply.session !== lesson.session || reply.blocked !== lesson.blocked ||
          !reply.suggestion || !sameEntry(reply.suggestion.rule, entry) ||
          reply.suggestion.rule.layout !== result.rule.layout || reply.suggestion.count !== result.count) {
          throw new Error('候选步骤与本次结果不一致，请手动示范')
        }

        setSample(result)
      } finally {
        work.cancel?.()
      }
    })
  }

  function demonstrate() {
    void task(async reader => {
      const result = await releaseBeforeChoice(guest, async check => {
        await recheck(reader)
        check()

        return demonstrateSearch(reader)
      })

      reader.assertCurrent()
      setSample(result)
    })
  }

  function run(planned?: ScheduledSearch) {
    const keyword = planned?.keyword ?? word.trim()

    if (!lesson?.rule || lesson.blocked || !validKeyword(keyword)) { return }
    const { revision, passes, rule: saved } = lesson
    const mode = passes === 2 ? 'search' : 'trial'
    setRecent(undefined)
    void task(async (reader, work) => {
      if (planned) {
        if (!planned.accept) { setLesson({ ...lesson, timing: undefined }) }
        globalThis.addEventListener('blur', stopScheduled)
      }

      function stopScheduled() {
        pause('unknown')
      }

      try {
        await dispatch(reader, work)
      } catch (failure) {
        if (planned?.accept && !work.controller.signal.aborted) { setLesson(undefined) }
        throw failure
      } finally {
        if (planned) {globalThis.removeEventListener('blur', stopScheduled)}
      }
    })

    async function finish(reader: LessonPage, permit: Lesson, fields: Record<string, unknown>) {
      const unresolved = '预约结果未确认，请重新打开学习搜索核对记录'

      const { ticket, ...result } = await api('finish', fields).catch(error => {
        if (!planned) { throw error }
        throw new Error(unresolved)
      })

      reader.assertCurrent()

      if (planned && (result.session !== permit.session || result.revision !== revision ||
        !result.rule || !sameEntry(result.rule, saved) || result.rule.layout !== saved.layout)) {
        throw new Error(unresolved)
      }

      planned?.accept?.({ ...result, ticket })

      return result
    }

    async function dispatch(reader: LessonPage, work: Work) {
      const permit = await api(planned?.accept ? 'schedule_next' : planned ? 'schedule_begin' : 'begin', {
        revision, mode, keyword, guard_version: 1, ...(planned && { ticket: planned.ticket })
      })

      const attempt = permit.attempt

      if (!attempt || !permit.rule) { throw new Error('未取得本次搜索许可') }

      hold(work, attempt, revision, permit.track_stop)

      try {
        reader.assertCurrent()

        if (permit.revision !== revision || permit.rule.path !== saved.path || permit.rule.parameter !== saved.parameter ||
          permit.rule.layout !== saved.layout) { throw new Error('搜索规则已改变，请重新打开') }

        let snapshot: LinkSnapshot | undefined
        let capturedPage: number | undefined

        const capture = mode === 'search' && articleLinksEnabled(permit)
          ? (value: LinkSnapshot) => {
            snapshot = value
            capturedPage = resultPage.current
          }
          : undefined

        const observation = await replaySearch(authorizedPage(reader, permit, api), saved, keyword, capture).catch(async error => {
          if (!work.controller.signal.aborted && error instanceof SearchInterrupted) { work.reason = error.reason }

          if (!(error instanceof SearchDrift)) { throw error }
          reader.assertCurrent()
          setWord('')

          try {
            const stopped = await api('drift', { revision, attempt, reason: error.reason })
            reader.assertCurrent()

            if (stopped.session !== permit.session || stopped.revision !== revision + 1 ||
              stopped.blocked !== error.reason || !stopped.rule || !sameEntry(stopped.rule, saved) ||
              stopped.rule.layout !== saved.layout) {
              throw new Error('改版处理结果未确认，请重新打开学习搜索核对当前规则')
            }

            work.cancel = undefined
            setLesson(stopped)
          } catch (reason) {
            if (!work.controller.signal.aborted) {setLesson(undefined)}
            throw reason
          }
        })

        if (!observation) { return }
        reader.assertCurrent()

        const result = await finish(reader, permit, {
          revision, attempt, ids: observation.ids, ...(snapshot && { links: snapshot.links })
        })

        work.cancel = undefined

        if (mode === 'search' && observation.ids.length) {
          const options = choicesFromSearch(result, observation.ids, snapshot)
          reading.remember(result, options, observation.ids)
          setRecent({
            search: attempt,
            ids: [...observation.ids],
            options: capturedPage === resultPage.current ? options : undefined
          })
        }

        setLesson(result)
        setWord(result.timing?.booking?.state === 'waiting' ? keyword : '')
        setMessage(`已核对 ${observation.ids.length} 条结果。${result.passes === 1 ? '请更换关键词再试一次。' : ''}`)
      } finally {
        work.cancel?.()
      }
    }
  }

  const waiting = lesson?.timing?.booking?.state === 'waiting'
  const locked = busy || waiting

  return <div className="max-h-[45%] shrink-0 space-y-2 overflow-y-auto px-3 py-2 text-xs">
    {!lesson && <Button disabled={busy} onClick={() => change('status')} size="sm" variant="outline">学习搜索</Button>}
    {lesson && <>
      <LessonHeading change={change} lesson={lesson} locked={locked} origin={origin} pause={() => pause('paused')} topic={topic} />
      <LessonSteps busy={locked} change={change} choose={layout => void task(async reader => {
          await recheck(reader)
          await inspect(reader, layout)
        })} demonstrate={demonstrate} discard={discard}
        discovery={{ busy, guest, origin, scan, probe }}
        lesson={lesson} offer={offer} sample={sample} />
      {lesson.rule && !sample && !offer && !lesson.blocked && !lesson.paused && <>
        <p>每次搜索仅访问一页。关键词会发送给当前网站和运营后端，后端核对结果编号。请勿输入敏感信息。</p>
        {articleLinksEnabled(lesson) &&
          <p>本机将核对可打开的链接、手机分享和已入库网址。打开文章前会另行确认。</p>}
        <div className="flex flex-wrap items-center gap-2">
          <LessonKeyword busy={locked} change={setWord} label="搜索关键词"
            placeholder={lesson.passes === 1 ? '换一个公开关键词' : '输入公开关键词'} value={word} />
          <Button disabled={locked || !validKeyword(word)} onClick={() => run()} size="sm">{lesson.passes === 2 ? '仅搜索一次' : '允许本次试跑'}</Button>
        </div>
        {lesson.timing && <SearchSchedule api={api} busy={busy} guest={guest} key={lesson.session + ':' + lesson.revision}
          origin={origin} pause={() => pause('unknown')} revision={lesson.revision} rule={lesson.rule} run={run}
          task={task} timing={lesson.timing} update={(timing, keepResults) => {
            setLesson({ ...lesson, timing })

            if (!keepResults) {setRecent(undefined)}
          }} word={word} />}
        <ReadingList api={api} busy={locked} current={lesson} guest={guest} list={reading}
          origin={origin} rule={lesson.rule} task={task} update={result => {
            setRecent(result)
            setMessage(result ? '已打开待读文章。请核对当前页后再预览。' : '已清空本组待读。')
          }} />
        <ArticleLessonPanel api={api} busy={locked} current={lesson} guest={guest}
          key={recent?.search} recent={recent} task={task} topic={topic}
          update={(result, text, clear) => {
            const timing = result.revision === lesson.revision ? lesson.timing : result.timing
            setLesson({ ...lesson, timing, article: result.article, revision: result.revision })
            setMessage(text)

            if (clear) {setRecent(undefined)}
          }} />
      </>}
    </>}
    {busy && <p role="status">正在核对，请保持此页面打开…</p>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
  </div>
}

interface StepsProps {
  offer?: SearchSections
  choose: (layout: SearchRule['layout']) => void
  discovery: DiscoveryProps
  busy: boolean
  lesson: Lesson
  sample?: Awaited<ReturnType<typeof demonstrateSearch>>
  change: (action: Change, version?: number) => void
  discard: () => void
  demonstrate: () => void
}

function RepairSearch({ lesson, discovery, sample }: Pick<StepsProps, 'lesson' | 'discovery' | 'sample'>) {
  if (!lesson.blocked) { return null }

  return <>
    <p role="alert">已暂停 · {driftLabels[lesson.blocked]}。原规则保持暂停，保存新版本后需重新试跑两次。</p>
    {!sample && <>
      <p>可返回首页或公开栏目查找新入口，也可以手动搜索后重新识别当前页。</p>
      <SearchDiscoveryPanel {...discovery} />
    </>}
  </>
}

function RulePreview({ lesson, sample }: Pick<StepsProps, 'lesson' | 'sample'>) {
  const prior = lesson.rule
  const rule = sample?.rule ?? prior

  if (!rule) { return null }

  if (lesson.blocked && !sample) { return <p>已暂停的步骤 · {describeRule(rule)}</p> }

  const changes = prior && sample ? [
    prior.path !== rule.path && '入口路径',
    prior.parameter !== rule.parameter && '关键词参数',
    prior.layout !== rule.layout && '结果布局'
  ].filter(Boolean) : []

  return <>
    {sample && prior && <>
      <p>原步骤 · {describeRule(prior)}</p>
      <p>{changes.length ? `本次变化 · ${changes.join('、')}` : '步骤与原版相同，保存后仍需重新验证。'}</p>
    </>}
    <p>打开 {rule.path}，将关键词填入网址参数 {rule.parameter}，核对{resultLayouts[rule.layout]}中的公开链接，最多 5 条。</p>
    {searchRoute(rule.path) === 'collection' &&
      <p>请保持栏目搜索框可见。保存和每次搜索时都会核对入口，换页后请返回原栏目。</p>}
    {searchRoute(rule.path) === 'root' &&
      <p>请保持首页搜索框可见。只读取明确标注的搜索结果区，保存和每次搜索时都会核对入口。</p>}
  </>
}

function LessonSteps({ busy, lesson, sample, change, discard, demonstrate, discovery, offer, choose }: StepsProps) {
  if (lesson.paused) { return <p role="status">搜索技能已停用。手动浏览仍可用。可在「运营平台 → 搜索技能」恢复。</p> }

  if (offer && !sample) { return <SectionChoices busy={busy} choose={choose} discard={discard} offer={offer} /> }
  const rule = sample?.rule || lesson.rule

  return <>
    <RepairSearch discovery={discovery} lesson={lesson} sample={sample} />
    {lesson.restored_from && <p>步骤来自版本 {lesson.restored_from}，验证记录与原版本分开。</p>}
    {!rule && <>
      <SearchDiscoveryPanel {...discovery} />
      <p>也可以在下方网站手动搜索一个公开词语，再识别网址结构和公开结果链接。不会读取输入框内容、保存示范词或调用模型。</p>
      <Button disabled={busy} onClick={demonstrate} size="sm" variant="outline">识别当前结果页</Button>
    </>}
    <RulePreview lesson={lesson} sample={sample} />
    {sample && <>
      <p>本次发现 {sample.count} 条。确认时会重新核对当前页的搜索条件、布局和结果顺序。保存只适用于当前主题，不授予自动执行权限。</p>
      {lesson.rule
        ? <>
          <Button disabled={busy} onClick={() => change('replace')} size="sm">保存为新版本并重新验证</Button>
          <Button disabled={busy} onClick={() => discard()} size="sm" variant="ghost">放弃修改</Button>
        </>
        : <>
          <Button disabled={busy} onClick={() => change('save')} size="sm">确认步骤</Button>
          <Button disabled={busy} onClick={discard} size="sm" variant="ghost">重新选择入口</Button>
        </>}
    </>}
    {lesson.rule && !sample && <>
      <Button disabled={busy} onClick={demonstrate} size="sm" variant="outline">重新识别当前页</Button>
      {lesson.history && <PreviousVersions busy={busy} history={lesson.history} restore={version => change('restore', version)} />}
    </>}
  </>
}

interface DeleteProps {
  busy: boolean
  onDelete: () => void
  topic: string
}

function DeleteLesson({ busy, onDelete, topic }: DeleteProps) {
  const [open, setOpen] = useState(false)

  return <>
    <Button disabled={busy} onClick={() => setOpen(true)} size="sm" variant="ghost">停用并删除规则</Button>
    {open && <ConfirmDialog confirmLabel="删除全部版本"
      description={`将删除「${topic}」为此网站保存的搜索和正文规则及历史版本，无法恢复。已保存的资料和手动平台入口不受影响。`}
      dismissOnConfirm onClose={() => setOpen(false)} onConfirm={onDelete} open title="删除搜索规则？" />}
  </>
}
