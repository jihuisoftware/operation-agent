import { Button, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { Navigate, useSearchParams } from 'react-router'

import { $workspaces, ownerKey, scopeKey } from '../workspace-state'

import { writer, type Writer } from './controller'
import { useEditorPosition } from './editor-position'
import { WritingEditor } from './editor'
import { journal } from './journal'
import { cachedDraft, draftListRevision, lastEditor, mountDraft } from './workspace'
import { WritingList } from './list'
import { scopedWritingLink, writingPath } from './navigation'
import { WritingPanels } from './panels'
import { base, blankDraft, hasDraftContent, type Draft } from './types'

interface PageProps { ctx: PluginContext }
interface SessionProps extends PageProps { controller: Writer; viewKey: string }

export function LegacyWriter() {
  const [params] = useSearchParams()
  const [request] = useState(() => crypto.randomUUID())
  const next = new URLSearchParams(params)
  if (!next.has('draft') && !next.has('new')) next.set('new', request)
  return <Navigate replace to={'/create?' + next} />
}

export function CreationPage({ ctx }: PageProps) {
  const [params] = useSearchParams()
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const key = scope ? scopeKey(owner, scope) : ''
  const [fresh] = useState(() => crypto.randomUUID())
  const explicit = params.has('draft') || params.has('new') || params.has('from_content')
  const search = params.toString()
  useEffect(() => {
    if (explicit && key) lastEditor.set(key, search)
  }, [explicit, key, search])
  if (!explicit) return <Navigate replace to={writingPath(lastEditor.get(key) || 'new=' + fresh)} />
  return <div className="flex h-full min-h-0 flex-col sm:flex-row">
    <aside className="max-h-44 overflow-auto border-b sm:h-full sm:max-h-none sm:w-56 sm:shrink-0 sm:border-r sm:border-b-0">
      <WritingList ctx={ctx} compact selected={params.get('draft')} />
    </aside>
    <div data-writing-scroll className="min-h-0 min-w-0 flex-1 overflow-auto"><WritingPage ctx={ctx} /></div>
  </div>
}

export function WritingPage({ ctx }: PageProps) {
  const [params, setParams] = useSearchParams(),
    [controller, setController] = useState<Writer | null>(null),
    [error, setError] = useState(''),
    [retry, setRetry] = useState(0)

  const owner = useValue(host.state.requestOwner),
    scope = useValue($workspaces)[ownerKey(owner)]?.selected

  const identity = params.get('draft'),
    creating = params.get('new'),
    source = params.get('from_content')

  const ownerScope = scope ? scopeKey(owner, scope) : ''
  useEffect(() => {
    if (!ownerScope) {
      return
    }

    let live = true,
      leave: (() => void) | undefined

    setController(null)
    setError('')

    const load = async () => {
      if (!identity && (!creating || source)) {
        if (!creating) {
          setParams(
            old => {
              const next = new URLSearchParams(old)
              next.set('new', crypto.randomUUID())

              return next
            },
            { replace: true }
          )

          return
        }

        const created = await ctx.rest<{ id: string }>(base, {
          method: 'POST',
          body: { id: creating, request_id: creating, ...(source ? { from_content: source } : {}) }
        })

        draftListRevision.set(draftListRevision.get() + 1)
        if (live) {
          setParams(
            old => {
              const next = new URLSearchParams(old)
              next.set('draft', created.id)
              next.delete('new')
              next.delete('from_content')

              return next
            },
            { replace: true }
          )
        }

        return
      }

      const id = identity || creating!
      const key = JSON.stringify([ownerScope, id])
      const cached = cachedDraft(key)
      if (cached) {
        leave = mountDraft(key, cached)
        setController(cached)
        return
      }
      const local = await journal(key)

      const draft = !identity && !local?.draft.revision
        ? blankDraft(id) : await loadDraft(ctx, id, local?.draft)
      if (!live) {
        return
      }

      const recovered = local && (local.dirty || local.pending) ? local : { draft, dirty: false }
      const instance = writer(ctx, key, recovered)
      leave = mountDraft(key, instance)
      setController(instance)

      if ((recovered.dirty && recovered.draft.revision > 0) || recovered.pending) {
        void instance.save().catch(() => undefined)
      }
    }

    void load().catch(reason => {
      if (live) {
        setError(String(reason))
      }
    })

    return () => {
      live = false
      leave?.()
    }
  }, [ctx, identity, creating, source, ownerScope, retry, setParams])

  return controller ? (
    <WritingSession viewKey={JSON.stringify([ownerScope, controller.state.get().draft.id])} controller={controller} ctx={ctx} />
  ) : (
    <div className="p-6">
      <p role="status">{error || '正在打开写作草稿…'}</p>
      {error && <Button onClick={() => setRetry(n => n + 1)}>重试</Button>}
    </div>
  )
}

function WritingSession({ controller, ctx, viewKey }: SessionProps) {
  const container = useEditorPosition(viewKey)
  const [params, setParams] = useSearchParams()
  const back = params.get('return')
  const state = useValue(controller.state),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [submitted, setSubmitted] = useState(''),
    [epoch, setEpoch] = useState(0)

  const canSave = hasDraftContent(state.draft)
  useEffect(() => {
    if (params.get('new') !== state.draft.id || state.draft.revision === 0) return
    const next = new URLSearchParams(params)
    next.delete('new')
    next.set('draft', state.draft.id)
    setParams(next, {replace:true})
  }, [params, setParams, state.draft.id, state.draft.revision])

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError('')

    try {
      await fn()
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
        event.preventDefault()
        void controller.save().catch(reason => setError(String(reason)))
      }
    }

    const online = () => {
      if (!controller.state.get().draft.revision && !controller.state.get().pending) return
      void controller.save().catch(() => undefined)
    }

    window.addEventListener('keydown', key)
    window.addEventListener('online', online)
    window.addEventListener('focus', online)

    return () => {
      window.removeEventListener('keydown', key)
      window.removeEventListener('online', online)
      window.removeEventListener('focus', online)
    }
  }, [controller])

  return (
    <main ref={container} className="flex min-h-full flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b p-3">
        {back !== null && <Button
          onClick={() =>
            void act(async () => {
              await controller.save()
              host.navigate(scopedWritingLink('/content?' + back))
            })
          }
          variant="ghost"
        >
          返回内容
        </Button>}
        <span className="mr-auto text-sm" role="status">
          {state.status}
        </span>
        <Button disabled={busy || state.conflict || !canSave} onClick={() => void act(controller.save)} variant="outline">
          保存草稿 ⌘S
        </Button>
        <Button
          disabled={busy || state.conflict || state.draft.archived || !canSave}
          onClick={() => void act(async () => setSubmitted((await controller.submit()).content_id))}
        >
          提交审核
        </Button>
      </header>
      {state.draft.origin.content_id && <p className="px-4 py-2 text-sm text-muted-foreground">提交审核会更新原内容并取消旧排期，请重新审核后安排发布时间。</p>}
      {(state.error || error) && (
        <p className="p-3" role="alert">
          {error || state.error}
        </p>
      )}
      <div className="flex flex-wrap gap-2 px-4 py-2">
        <Button
          disabled={busy || !canSave || !state.draft.revision}
          onClick={() => void act(async () => host.navigate(writingPath(`draft=${(await controller.copy()).id}`)))}
          size="sm"
          variant="ghost"
        >
          另存副本
        </Button>
        {state.conflict && (
          <Button
            disabled={busy}
            onClick={() =>
              void act(async () => {
                await controller.reload()
                setEpoch(n => n + 1)
              })
            }
            size="sm"
            variant="outline"
          >
            放弃本机修改，载入服务器版本
          </Button>
        )}
        {submitted && (
          <Button onClick={() => host.navigate(`/content?tab=drafts&record=${submitted}`)} variant="link">
            已提交，前往审核与排期
          </Button>
        )}
      </div>
      <fieldset className="min-w-0 flex-1" disabled={busy || state.draft.archived}>
        <input
          aria-label="稿件标题"
          className="w-full border-b bg-background px-8 py-5 text-2xl font-semibold outline-none"
          maxLength={200}
          onChange={event => controller.edit({ title: event.target.value })}
          placeholder="为文章写一个标题"
          value={state.draft.title}
        />
        <p className="px-8 py-2 text-xs text-muted-foreground">
          上传或粘贴图片即确认拥有使用权。
        </p>
        <div className="flex flex-col xl:flex-row">
          <WritingEditor viewKey={viewKey} controller={controller} ctx={ctx} disabled={busy || state.draft.archived} key={epoch} />
          <WritingPanels initialCover={params.get('panel') === 'cover'} controller={controller} ctx={ctx} />
        </div>
      </fieldset>
    </main>
  )
}

async function loadDraft(ctx: PluginContext, id: string, fallback?: Draft) {
  try {
    return await ctx.rest<Draft>(`${base}/${id}`)
  } catch (reason) {
    if (!fallback || /40[134]/.test(String(reason))) throw reason
    return fallback
  }
}
