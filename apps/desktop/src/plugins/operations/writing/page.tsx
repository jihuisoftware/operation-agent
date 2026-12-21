import { Button, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { Navigate, useSearchParams } from 'react-router'

import { $workspaces, ownerKey, scopeKey } from '../workspace-state'

import { writer, type Writer } from './controller'
import { WritingEditor } from './editor'
import { useEditorPosition } from './editor-position'
import { journal } from './journal'
import { WritingList } from './list'
import { scopedWritingLink, writingPath } from './navigation'
import { WritingPanels } from './panels'
import { base, blankDraft, type Draft, hasDraftContent, type SubmissionTarget } from './types'
import { cachedDraft, draftListRevision, lastEditor, mountDraft } from './workspace'

interface PageProps { ctx: PluginContext }
interface SessionProps extends PageProps { controller: Writer; viewKey: string }

export function LegacyWriter() {
  const [params] = useSearchParams()
  const [request] = useState(() => crypto.randomUUID())
  const next = new URLSearchParams(params)

  if (!next.has('draft') && !next.has('new')) {next.set('new', request)}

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
    if (explicit && key) {lastEditor.set(key, search)}
  }, [explicit, key, search])

  if (!explicit) {return <Navigate replace to={writingPath(lastEditor.get(key) || 'new=' + fresh)} />}

  return <div className="flex h-full min-h-0 flex-col sm:flex-row">
    <aside className="max-h-44 overflow-auto border-b sm:h-full sm:max-h-none sm:w-56 sm:shrink-0 sm:border-r sm:border-b-0">
      <WritingList compact ctx={ctx} selected={params.get('draft')} />
    </aside>
    <div className="min-h-0 min-w-0 flex-1 overflow-auto" data-writing-scroll><WritingPage ctx={ctx} /></div>
  </div>
}

export function WritingPage({ ctx }: PageProps) {
  const [params] = useSearchParams()
  const [fresh] = useState(() => crypto.randomUUID())
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const id = params.get('draft') || params.get('new')

  if (!scope) {return <p role="status">正在打开写作草稿…</p>}

  if (!id) {
    const next = new URLSearchParams(params)
    next.set('new', fresh)

    return <Navigate replace to={writingPath(next.toString())} />
  }

  const viewKey = JSON.stringify([scopeKey(owner, scope), id])

  return <DraftLoader ctx={ctx} id={id} key={viewKey} viewKey={viewKey} />
}

interface LoaderProps extends PageProps {
  viewKey: string
  id: string
}

function DraftLoader({ ctx, viewKey, id }: LoaderProps) {
  const [params] = useSearchParams()
  // The first save replaces ?new with ?draft. Keep the same editor and selection.
  const [identity] = useState(() => params.get('draft'))
  const [source] = useState(() => params.get('from_content'))
  const [controller, setController] = useState<Writer | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let live = true,
      leave: (() => void) | undefined

    setController(null)
    setError('')

    const load = async () => {
      const key = viewKey
      const cached = cachedDraft(key)

      if (cached) {
        leave = mountDraft(key, cached)
        setController(cached)

        return
      }

      const local = await journal(key)

      let draft: Draft

      if (local?.dirty || local?.pending) {draft = local.draft}
      else if (identity || local?.draft.revision) {draft = await loadDraft(ctx, id, local?.draft)}
      else if (source) {
        const seed = await ctx.rest<Partial<Draft>>(`${base}/from-content/${encodeURIComponent(source)}`)
        draft = { ...blankDraft(id), ...seed }
      } else {draft = blankDraft(id)}

      if (!live) {
        return
      }

      const recovered = local && (local.dirty || local.pending) ? local : { draft, dirty: false }
      const instance = writer(ctx, key, recovered)
      leave = mountDraft(key, instance)
      setController(instance)

      if ((recovered.dirty && (recovered.draft.revision > 0 || recovered.draft.origin.content_id)) || recovered.pending) {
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
  }, [ctx, identity, id, source, viewKey, retry])

  return controller ? (
    <WritingSession controller={controller} ctx={ctx} viewKey={viewKey} />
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
    [choice, setChoice] = useState<SubmissionTarget>(),
    [epoch, setEpoch] = useState(0)

  const canSave = hasDraftContent(state.draft)

  const submitted = !state.dirty && state.draft.last_submission?.revision === state.draft.revision
    ? state.draft.last_submission.content_id : undefined

  const editing = state.draft.origin.content_id && (state.draft.last_submission ||
    (!state.draft.copied_from && !state.draft.folder_revision))

  const destination = choice ?? state.draft.submission_target

  const submit = async (mode?: 'new' | 'update') => {
    const result = await controller.submit(mode, mode === 'update' ? choice?.revision : undefined)
    setChoice(result.choice)

    if (result.content_id) {draftListRevision.set(draftListRevision.get() + 1)}
  }

  useEffect(() => { if (state.dirty) {setChoice(undefined)} }, [state.dirty])
  useEffect(() => {
    if (params.get('new') !== state.draft.id || state.draft.revision === 0) {return}
    const next = new URLSearchParams(params)
    next.delete('new')
    next.delete('from_content')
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
      if (!controller.state.get().draft.revision && !controller.state.get().pending) {return}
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
    <main className="flex min-h-full flex-col" ref={container}>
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
          disabled={busy || state.conflict || state.draft.archived || !canSave || Boolean(submitted || choice)}
          onClick={() => void act(() => submit())}
        >
          提交审核
        </Button>
      </header>
      {choice ? (
        <section aria-label="选择提交方式" className="space-y-2 bg-muted px-4 py-3 text-sm">
          <p role="alert">{choice.state === 'missing'
            ? '原文章已删除。草稿已保留，可以作为新文章提交审核。'
            : `原文章《${choice.title}》已变化。更新会覆盖当前版本并取消旧排期，其他草稿不受影响。`}</p>
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={() => void act(() => submit('new'))}>作为新文章提交</Button>
            {choice.state === 'changed' && <Button disabled={busy} onClick={() => void act(() => submit('update'))}
              variant="outline">确认更新原文章</Button>}
            <Button disabled={busy} onClick={() => setChoice(undefined)} variant="ghost">继续编辑</Button>
          </div>
        </section>
      ) : !submitted && editing && destination?.state === 'missing' ? (
        <p className="px-4 py-2 text-sm text-muted-foreground">原文章已删除。提交审核时可以选择作为新文章提交。</p>
      ) : !submitted && editing && destination?.state === 'changed' ? (
        <p className="px-4 py-2 text-sm text-muted-foreground">原文章已变化。提交审核时可以选择更新原文章或创建新文章。</p>
      ) : !submitted && editing ? (
        <p className="px-4 py-2 text-sm text-muted-foreground">提交审核会更新原文章并取消旧排期，其他草稿不受影响。</p>
      ) : !submitted && state.draft.copied_from ? (
        <p className="px-4 py-2 text-sm text-muted-foreground">副本将作为新文章提交审核，保留原文章和排期。</p>
      ) : null}
      {(state.error || error) && (
        <p className="p-3" role="alert">
          {error || state.error}
        </p>
      )}
      <div className="flex flex-wrap gap-2 px-4 py-2">
        <Button
          disabled={busy || !canSave || (!state.draft.revision && !editing)}
          onClick={() => void act(async () => {
            const copy = await controller.copy()
            draftListRevision.set(draftListRevision.get() + 1)
            host.navigate(writingPath(`draft=${copy.id}`))
          })}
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
          <Button onClick={() => host.navigate(scopedWritingLink(`/content?tab=drafts&record=${submitted}`))} variant="link">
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
          ref={controller.navigation.title}
          value={state.draft.title}
        />
        <p className="px-8 py-2 text-xs text-muted-foreground">
          上传或粘贴图片即确认拥有使用权。
        </p>
        <div className="flex flex-col xl:flex-row">
          <WritingEditor controller={controller} ctx={ctx} disabled={busy || state.draft.archived} key={epoch} viewKey={viewKey} />
          <WritingPanels controller={controller} ctx={ctx} initialCover={params.get('panel') === 'cover'} />
        </div>
      </fieldset>
    </main>
  )
}

async function loadDraft(ctx: PluginContext, id: string, fallback?: Draft) {
  try {
    return await ctx.rest<Draft>(`${base}/${id}`)
  } catch (reason) {
    if (!fallback || /40[134]/.test(String(reason))) {throw reason}

    return fallback
  }
}
