import './training.css'

import { Button, Codicon, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useMemo, useRef, useState } from 'react'

import { $workspaces, ownerKey, scopePath } from '../workspace-state'

import { Coach } from './coach'
import { ExampleLibrary } from './library'
import { backToSources, backToTopics, expired, fromTopics, loadSelection } from './selection'
import { Shelf } from './shelf'
import { Exercise, NewExercise } from './studio'
import { type Catalog, findVersion, type LinkPreview, type Room, type TrialSource } from './types'
import { WebsiteGoal } from './website'

interface Props {
  ctx: PluginContext
  initialArticle: string
  initialPlatform: string
  materialSet?: string
}

export function WritingTraining(props: Props) {
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const [platform, setPlatform] = useState(props.initialPlatform)
  const path = scope ? scopePath('/writing-training', scope) : '/writing-training'
  const query = path + (scope ? '&' : '?') + 'platform=' + encodeURIComponent(platform)
  const key = JSON.stringify([ownerKey(owner), query, props.initialArticle, props.materialSet])

  return <Workspace {...props} key={key} path={path} platform={platform} query={query} switchPlatform={setPlatform} />
}

interface LoadingProps {
  error: string
  platform: string
  materialSet?: string
  switchPlatform: (id: string) => void
  reload: () => void
}

function Loading({ error, platform, materialSet, switchPlatform, reload }: LoadingProps) {
  if (!error) {
    return (
      <p className="p-6" role="status">
        正在打开写作训练室…
      </p>
    )
  }

  return (
    <div className="p-6" role="alert">
      {error}
      <Button onClick={reload} size="sm" variant="link">
        刷新训练室
      </Button>
      {platform.startsWith('manual-') && (
        <Button onClick={() => switchPlatform('xiaohongshu')} size="sm" variant="link">
          返回小红书训练室
        </Button>
      )}
      {materialSet && (fromTopics(materialSet) ? (
        <Button onClick={backToTopics} size="sm" variant="link">
          返回选题管理
        </Button>
      ) : (
        <Button onClick={backToSources} size="sm" variant="link">
          返回来源素材库
        </Button>
      ))}
    </div>
  )
}

function keepsExerciseOpen(action: string) {
  return action === 'reference' || (action.startsWith('library_') && action !== 'library_train')
}

function Workspace({
  ctx,
  path,
  query,
  platform,
  switchPlatform,
  initialArticle,
  materialSet,
  initialPlatform
}: Props & {
  path: string
  query: string
  platform: string
  switchPlatform: (site: string) => void
}) {
  const [data, setData] = useState<Catalog & { signal: AbortSignal }>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selected, select] = useState('')
  const [view, show] = useState<'exercise' | 'learning' | 'examples'>('exercise')
  const [dropped, drop] = useState<File[]>()
  const learning = view === 'learning'
  const library = view === 'examples'
  const [browsing, browse] = useState(false)
  const [busy, setBusy] = useState('')
  const [reload, refresh] = useState(0)
  const [importKey, setImport] = useState(!materialSet && initialPlatform === platform ? initialArticle : '')
  const working = useRef(false)
  const openedVersion = useRef(false)
  const desk = useRef<HTMLDivElement>(null)
  const journal = useMemo(() => JSON.stringify(['training', host.state.requestOwner.get(), data?.scope]), [data?.scope])
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setBusy('')
    setError('')
    setNotice('')
    setData(undefined)

    const selection = openedVersion.current ? '' : materialSet
    const pending = selection ? loadSelection(ctx, selection, platform) : ctx.rest<Catalog>(query)
    void pending
      .then(next => {
        if (signal.aborted) {
          return
        }

        setData({ ...next, signal })

        const last = ctx.storage.get<string>(
          JSON.stringify(['training', host.state.requestOwner.get(), next.scope]) + ':selected',
          ''
        )

        select(!selection && last && findVersion(next, last) ? last : '')
      })
      .catch(e => {
        if (!signal.aborted) {
          setError(e instanceof Error && e.message === expired ? expired : detail(e))
        }
      })

    return () => {
      controller.abort()
    }
  }, [ctx, query, reload, platform, materialSet])

  function pick(id: string) {
    if (id) {
      openedVersion.current = true
    }

    show('exercise')
    browse(false)
    setNotice('')
    setError('')
    select(id)
    ctx.storage.set(journal + ':selected', id)

    if (desk.current) {
      desk.current.scrollTop = 0
    }
  }

  async function run(action: string, fields: Record<string, unknown> = {}) {
    if (!data || !data.active || data.signal.aborted || working.current) {
      return false
    }

    const { signal } = data
    working.current = true
    setBusy(action)
    setError('')
    setNotice('')

    try {
      const result = await ctx.rest<Catalog>(path, {
        method: 'POST',
        timeoutMs: 380000,
        body: {
          ...fields,
          action,
          request_id: crypto.randomUUID(),
          stamp: data.stamp,
          scope: data.scope,
          platform: data.platform,
          version_id: fields.version_id ?? selected
        }
      })

      if (signal.aborted) {
        return false
      }

      if (action === 'delete') {
        const deleted = findVersion(data, selected)

        for (const v of deleted?.item.versions ?? []) {
          ctx.storage.remove(journal + ':edit:' + v.id)
        }
      }

      if (keepsExerciseOpen(action)) {
        setData({
          ...data,
          stamp: result.stamp,
          sessions: result.sessions,
          library: result.library,
          stats: result.stats
        })
      } else {
        // A failed first exercise returns an ordinary catalog. Keep the reviewed
        // editions and the proposal boundary when the user elects to retry.
        const next =
          data.materialSet && !selected && !result.selected
            ? await loadSelection(ctx, data.materialSet, platform)
            : result

        if (signal.aborted) {
          return false
        }

        setData({ ...next, signal })
        setImport('')

        if (!['rule', 'retain', 'favorite', 'best', 'creative_edit'].includes(action)) {
          pick(result.selected)
        }
      }

      setNotice(result.notice)

      return !/未完成|上一请求/.test(result.notice)
    } catch (e) {
      if (!signal.aborted) {
        setError(detail(e))
      }

      return false
    } finally {
      working.current = false

      if (!signal.aborted) {
        setBusy('')
      }
    }
  }

  const retry = (
    <Button onClick={() => refresh(n => n + 1)} size="sm" variant="link">
      刷新训练室
    </Button>
  )

  if (!data) {
    return (
      <Loading
        error={error}
        materialSet={materialSet}
        platform={platform}
        reload={() => refresh(n => n + 1)}
        switchPlatform={switchPlatform}
      />
    )
  }

  const target = findVersion(data, selected)

  const room: Room = {
    ctx,
    data,
    selected,
    busy,
    pick,
    run,
    storage: ctx.storage,
    journal,
    previewLink: (url, embedded) =>
      ctx.rest<LinkPreview>(path.replace('/writing-training', '/writing-training/link'), {
        method: 'POST',
        timeoutMs: embedded ? 380000 : 35000,
        body: { platform: data.platform, scope: data.scope, stamp: data.stamp, url, embedded }
      }),
    readExample: item =>
      ctx.rest<{ title: string; body: string }>(path.replace('/writing-training', '/writing-training/example'), {
        method: 'POST',
        body: {
          platform: data.platform,
          scope: data.scope,
          stamp: data.stamp,
          example_id: item.id,
          kind: item.kind,
          revision: item.revision
        }
      }),
    evidence: async version_id => {
      const endpoint = path.replace('/writing-training', '/writing-training/evidence')

      const result = await ctx.rest<{ items: TrialSource[] }>(endpoint, {
        method: 'POST',
        body: { version_id, platform: data.platform, scope: data.scope, stamp: data.stamp }
      })

      return result.items
    },
    openReview: id => {
      const link = new URLSearchParams(path.split('?')[1] || '')
      link.set('tab', 'drafts')
      link.set('record', id)
      host.navigate('/content?' + link)
    }
  }

  const proposed = data.works.find(w => w.id === importKey)
  const locked = Boolean(busy)

  return (
    <section
      aria-label="写作训练室"
      className="training-room text-sm"
      onDragOver={e => {
        if (e.dataTransfer.types.includes('Files')) {
          e.preventDefault()
          e.stopPropagation()
          e.dataTransfer.dropEffect = locked || !data.active ? 'none' : 'copy'
        }
      }}
      onDrop={e => {
        if (!e.dataTransfer.files.length) {
          return
        }

        e.preventDefault()
        e.stopPropagation()

        if (locked || !data.active) {
          return
        }

        show('examples')
        browse(false)
        setNotice('')
        drop(Array.from(e.dataTransfer.files))
      }}
    >
      <header className="tr-top">
        <div className="flex min-w-0 items-center gap-2">
          <Button
            aria-expanded={browsing}
            className="tr-library-toggle"
            disabled={locked}
            onClick={() => browse(!browsing)}
            size="sm"
            variant="outline"
          >
            {browsing ? '返回' : '文章列表'}
          </Button>
          <h2 className="tr-name shrink-0 font-semibold">写作训练室</h2>
          <span className="tr-topic truncate text-xs text-muted-foreground">{data.topic}</span>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="训练平台"
            className="tr-select"
            disabled={locked || !!data.proposal?.card}
            onChange={e => switchPlatform(e.target.value)}
            value={data.platform}
          >
            {Object.entries(data.platforms).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
          <Button
            aria-pressed={library}
            disabled={locked}
            onClick={() => {
              show(library ? 'exercise' : 'examples')
              browse(false)
              setNotice('')
            }}
            size="sm"
            variant={library ? 'secondary' : 'ghost'}
          >
            <Codicon name={library ? 'arrow-left' : 'library'} />
            {library ? '返回训练' : '范文库'}
          </Button>
          <Button
            aria-pressed={learning}
            disabled={locked}
            onClick={() => {
              show(learning ? 'exercise' : 'learning')
              browse(false)
              setNotice('')
            }}
            size="sm"
            variant="ghost"
          >
            <Codicon name={learning ? 'arrow-left' : 'book'} />
            {learning ? '返回训练' : '学习记录'}
          </Button>
        </div>
      </header>
      {!data.active && <p className="tr-banner">当前业务已暂停或已切换，仅可查看记录。</p>}
      {error && (
        <div className="tr-banner text-destructive" role="alert">
          {error}
          {retry}
        </div>
      )}
      <RoomNotice busy={busy} notice={notice} />
      {importKey && (
        <div className="tr-banner flex flex-wrap items-center gap-2">
          {proposed ? (
            <>
              <span>「{proposed.title}」将在训练室中独立批改，原稿不变。</span>
              <Button
                disabled={!data.active || locked}
                onClick={() => void run('import', { article: proposed.id, content_revision: proposed.revision })}
                size="sm"
              >
                导入训练副本
              </Button>
            </>
          ) : (
            '当前账号没有找到对应稿件，请从已有文章中选择。'
          )}
          <Button onClick={() => setImport('')} size="sm" variant="ghost">
            取消
          </Button>
        </div>
      )}
      <div className="tr-grid" data-browsing={browsing}>
        <Shelf room={room} />
        <div className="tr-center" hidden={view !== 'exercise'} ref={desk}>
          {data.website && (
            <WebsiteGoal
              busy={locked}
              platform={platform}
              refresh={() => refresh(n => n + 1)}
              version={target?.row}
              website={data.website}
            />
          )}
          <fieldset className="min-w-0" disabled={locked || !data.active}>
            {target ? <Exercise key={target.row.id} {...target} room={room} /> : <NewExercise room={room} />}
          </fieldset>
        </div>
        <ExampleLibrary choose={drop} files={dropped} key={data.scope} room={room} visible={library} />
        {learning && <Coach room={room} target={target} />}
      </div>
    </section>
  )
}

function detail(e: unknown) {
  const text = String(e)

  return text.match(/"detail"\s*:\s*"([^"]+)"/)?.[1] ?? '没有收到完整结果，请先刷新训练室核对记录，再决定是否重试。'
}

function RoomNotice({ busy, notice }: { busy: string; notice: string }) {
  if (busy) {
    const progress = ['learn', 'next', 'rewrite'].includes(busy)
      ? 'AI 正在阅读批改…'
      : ['generate', 'topic_trial', 'retry'].includes(busy)
        ? 'AI 正在试写…'
        : '正在保存…'

    return (
      <div className="tr-banner" role="status">
        {progress}
      </div>
    )
  }

  if (!notice) {
    return null
  }

  return (
    <div
      className={/未完成|未取得|上一请求|已提交到待审核|范文|写作参考/.test(notice) ? 'tr-banner' : 'sr-only'}
      role="status"
    >
      {notice}
    </div>
  )
}
