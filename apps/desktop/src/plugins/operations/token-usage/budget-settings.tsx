import { Button, type CronBlueprintOwner, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type ModelBudget, ModelBudgetFields } from '../model-budget-fields'
import { $workspaces, loadWorkspaces, ownerKey, scopePath } from '../workspace-state'

import { BudgetReceipts } from './budget-receipts'

interface Snapshot {
  version: number
  config: ModelBudget
  day?: string
  usage?: { calls: number; tokens: number; pending: number; unknown: number }
}

interface EditorProps {
  ctx: PluginContext
  path: string
  shared?: boolean
  readOnly: boolean
  revision?: number
  onSaved?: () => void
}

export function BudgetEditor({ ctx, path, shared, readOnly, revision = 0, onSaved }: EditorProps) {
  const name = shared ? '共享预算' : '主题预算'
  const [saved, setSaved] = useState<Snapshot | null>(null)
  const [draft, setDraft] = useState<Pick<Snapshot, 'version' | 'config'> | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [retry, setRetry] = useState(0)
  const request = useRef(0)
  const pendingSave = useRef<AbortController | null>(null)
  useEffect(() => () => pendingSave.current?.abort(), [])

  useEffect(() => {
    let live = true
    const id = request.current
    void ctx.rest<Snapshot>(path).then(value => {
      if (live && request.current === id) {
        setSaved(value)
        setError('')
      }
    }, reason => {
      if (live && request.current === id) { setError(String(reason)) }
    })

    return () => { live = false }
  }, [ctx, path, retry, revision])

  const current = draft ?? saved

  const save = async () => {
    if (!current || busy || readOnly) { return }
    const pending = new AbortController()
    pendingSave.current = pending
    request.current++
    setBusy(true)
    setError('')
    setNotice('')

    try {
      const result = await ctx.rest<Snapshot>(path, {
        method: 'PUT', body: { version: current.version, config: { tokens: current.config.tokens } }
      })

      if (!pending.signal.aborted) {
        request.current++
        setSaved(result)
        setDraft(null)
        setNotice(name + '已保存')
        onSaved?.()
      }
    } catch (e) {
      if (!pending.signal.aborted) {setError(String(e))}
    } finally {
      if (!pending.signal.aborted) { setBusy(false) }
    }
  }

  return <section aria-label={name} className="space-y-2">
    {current && <fieldset disabled={readOnly || busy}>
      <ModelBudgetFields onChange={tokens => {
        setDraft({ version: current.version, config: { tokens } }); setNotice('')
      }} shared={shared} value={current.config.tokens} />
    </fieldset>}
    {saved?.usage && <p className="text-xs text-muted-foreground">{saved.day}：正常调用 {saved.usage.calls} 次，已统计用量 {saved.usage.tokens.toLocaleString()} Token；{saved.usage.pending} 次尚未返回，{saved.usage.unknown} 次用量未确认。</p>}
    {!current && !error && <p role="status">正在读取{name}…</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!readOnly && <Button disabled={busy || !current} onClick={() => void save()}>保存{name}</Button>}
    {error && <Button disabled={busy} onClick={() => { setDraft(null); setSaved(null); setRetry(n => n + 1) }} variant="ghost">重新读取{name}</Button>}
  </section>
}

function BudgetScopes({ ctx, owner }: { ctx: PluginContext; owner: CronBlueprintOwner }) {
  const state = useValue($workspaces)[ownerKey(owner)]
  const [revision, setRevision] = useState(0)
  useEffect(() => { void loadWorkspaces(ctx, owner) }, [ctx, owner])
  const { catalog, selected } = state ?? {}
  const topic = catalog?.topics.find(t => t.id === selected?.topic_id && t.business_id === selected.business_id)
  const business = catalog?.businesses.find(b => b.id === topic?.business_id)

  if (!selected || !topic || !business || !catalog) {
    if (state?.error) {
      return <p role="alert">{state.error} <Button onClick={() => void loadWorkspaces(ctx, owner)} variant="link">重新读取主题</Button></p>
    }

    return <p role="status">{catalog ? '暂无可查看预算的主题' : '正在读取业务与主题…'}</p>
  }

  const archived = Boolean(topic.archived || business.archived)
  const writable = archived && catalog.topics.find(t => !t.archived && catalog.businesses.some(b => b.id === t.business_id && !b.archived))
  const sharedScope = writable ? { business_id: writable.business_id, topic_id: writable.id } : selected
  const topicPath = scopePath('/model-budget/topic', selected)
  const sharedPath = scopePath('/model-budget', sharedScope)

  return <div className="grid gap-5 @[44rem]:grid-cols-2">
    <h3 className="col-span-full font-medium">{business.name} / {topic.name}{archived && '（已归档，只读）'}</h3>
    <BudgetEditor ctx={ctx} key={topicPath} onSaved={() => setRevision(n => n + 1)} path={topicPath} readOnly={archived} />
    <BudgetEditor ctx={ctx} key={sharedPath} path={sharedPath} readOnly={archived && !writable} revision={revision} shared />
    <BudgetReceipts ctx={ctx} key={JSON.stringify([topicPath, archived])}
      onChange={() => setRevision(n => n + 1)} readOnly={archived} scope={selected} />
  </div>
}

export function BudgetSettings(props: { ctx: PluginContext; owner: CronBlueprintOwner }) {
  const [opened, setOpened] = useState(false)

  return <details className="space-y-3" onToggle={event => { if (event.currentTarget.open) {setOpened(true)} }}>
    <summary className="cursor-pointer font-medium">预算设置</summary>
    <p className="text-xs text-muted-foreground">按已统计用量判断。达到主题或共享上限后暂停启动新阶段，进行中的阶段可继续完成，超出部分照常计入。</p>
    {opened && <BudgetScopes {...props} />}
  </details>
}
