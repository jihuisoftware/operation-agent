import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  Input,
  host,
  type CronBlueprintOwner,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { AssistantAvatar } from './assistant-avatar'
import { guardWorkspaceChange, WORKSPACES_PATH } from './workspace-navigation'
import { $workspaces, chooseScope, ownerKey, loadWorkspaces, type WorkspaceBusiness } from './workspace-state'

export interface AssistantProfile {
  name?: string
  avatar?: string
  portrait?:string
  style?: string
  revision: number
}
interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  business: WorkspaceBusiness
  sidebar?: boolean
}
interface Primary {
  business: string
  name: string
  session_id: string | null
  read_only: boolean
  epoch: number
  assistant: AssistantProfile
}
interface Transcript {
  items: { role: string; content: string }[]
  more: boolean
}
const openings = new Map<string, symbol>()

function businessScope(owner: CronBlueprintOwner, business: WorkspaceBusiness) {
  const state = () => $workspaces.get()[ownerKey(owner)]
  const selected = state().selected
  const topics = state().catalog?.topics.filter(t => t.business_id === business.id && !t.archived) ?? []
  const topic = topics.find(t => t.id === selected?.topic_id) ?? topics[0]
  if (!topic) throw new Error('业务没有可用主题，请先在业务与主题中检查')
  const scope = { business_id: business.id, topic_id: topic.id }
  return scope
}

export async function openBusinessConversation({ ctx, owner, business }: Props, valid: () => boolean, existing?:Primary) {
  const state = () => $workspaces.get()[ownerKey(owner)]
  const initial = state()?.selected
  const route = (await host.profileRoutes()).find(
    r =>
      (owner.connectionId ? r.connectionId === owner.connectionId : r.primary) &&
      r.profile === (owner.profile || 'default')
  )
  if (!route) throw new Error('请先确认当前配置空间的连接')
  if (!valid()) return
  const current = existing ?? await ctx.rest<Primary>(
    '/assistant/business-chat?' + new URLSearchParams({ business: business.id }),
    { owner }
  )
  if (!valid()) return
  if (current.read_only || current.business !== business.id || current.epoch !== state().catalog?.run_epoch) {
    await loadWorkspaces(ctx, owner)
    throw new Error('业务已切换，请重新选择当前业务')
  }
  const selected = state().selected
  const scope = businessScope(owner, business)
  let cwd: string | undefined
  if (!current.session_id && business.folder) {
    const folder = await ctx.rest<{ folder?: string; problem?: string }>(
      '/business-folder?' + new URLSearchParams(scope),
      { owner }
    )
    if (folder.problem || !folder.folder) throw new Error(folder.problem || '业务工作目录无法打开')
    cwd = folder.folder
  }
  if (!valid() || state().selected !== initial || current.epoch !== state().catalog?.run_epoch) return
  if (selected?.business_id !== business.id || selected?.topic_id !== scope.topic_id) chooseScope(owner, scope, false)
  if (current.session_id) {
    await host.openSession(current.session_id, { route, profile: route.profile })
    return
  }
  await host.newChat(route, {
    reuseOpenOrigin: true,
    firstMessage: {
      toolsets: ['operations', 'clarify'],
      cwd,
      requestId: crypto.randomUUID(),
      origin: {
        label: current.name + ' · ' + (current.assistant.name || '业务会话'),
        pluginId: 'operations',
        preparePath: '/assistant/prepare?' + new URLSearchParams({ kind: 'business', business: business.id })
      }
    }
  })
}

function ReadOnlyHistory({ ctx, owner, business, close }: Props & { close: () => void }) {
  const [page, setPage] = useState(0)
  const [history, setHistory] = useState<Transcript>()
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    let live = true
    const params = new URLSearchParams({ business: business.id, offset: String(page * 100) })
    void ctx
      .rest<Transcript>('/assistant/business-history?' + params, { owner })
      .then(result => {
        if (live) setHistory(prev => ({ ...result, items: [...result.items, ...(prev?.items || [])] }))
      })
      .catch(e => {
        if (live) setError(String(e))
      })
    return () => {
      live = false
    }
  }, [ctx, owner, business.id, page])
  const items = history?.items.filter(row => row.content.toLowerCase().includes(query.trim().toLowerCase()))
  return (
    <Dialog
      open
      onOpenChange={open => {
        if (!open) close()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="assistant-portrait-pane flex items-center gap-2"><AssistantAvatar business={business.id} profile={business.assistant} owner={owner} ctx={ctx} size={28} kind="reply"/>{business.name} · 会话记录</DialogTitle>
          <DialogDescription>仅供查看。打开历史不会恢复运营或切换账号。</DialogDescription>
        </DialogHeader>
        <Input
          aria-label="搜索已加载的消息"
          value={query}
          onChange={e => setQuery(e.target.value)}
          placeholder="搜索已加载的消息"
        />
        <div className="max-h-[55vh] space-y-3 overflow-auto text-sm">
          {error && <p role="alert">{error}</p>}
          {!error && !history && <p role="status">正在读取会话…</p>}
          {history?.more && (
            <Button
              size="sm"
              variant="link"
              onClick={() => {
                setHistory({ ...history, more: false })
                setPage(n => n + 1)
              }}
            >
              加载更早的消息
            </Button>
          )}
          {items?.map((row, i) => (
            <article key={i}>
              <strong>{row.role === 'user' ? '我' : business.assistant?.name || '业务助手'}</strong>
              <p className="whitespace-pre-wrap break-words">{row.content}</p>
            </article>
          ))}
          {items?.length === 0 && <p>{query ? '已加载的消息中没有匹配内容' : '暂无业务会话记录'}</p>}
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function BusinessChat(props: Props) {
  const { owner, business, sidebar, ctx } = props
  const key = ownerKey(owner)
  const catalog = useValue($workspaces)[key]?.catalog
  const [history, setHistory] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const live = useRef(true)
  const opening = useRef(false)
  useEffect(() => {
    live.current = true
    return () => {
      live.current = false
    }
  }, [])
  const readonly = Boolean(business.archived || business.paused || catalog?.current_business_id !== business.id)
  const label = readonly ? '查看会话记录' : '业务会话'
  const open = async () => {
    if (opening.current || !live.current) return
    const token = Symbol()
    openings.set(key, token)
    const valid = () => live.current && openings.get(key) === token && ownerKey(host.state.requestOwner.get()) === key
    opening.current = true
    setBusy(true)
    setError('')
    try {
      await openBusinessConversation(props, valid)
    } catch (e) {
      if (valid()) setError(String(e))
    } finally {
      if (openings.get(key) === token) openings.delete(key)
      opening.current = false
      if (live.current) setBusy(false)
    }
  }
  const assistant = business.assistant
  return (
    <div className="assistant-portrait-pane min-w-0">
      <Button
        aria-label={business.name + ' · ' + label}
        title={business.name + ' · ' + label}
        variant={sidebar ? 'ghost' : 'outline'}
        size="sm"
        disabled={busy}
        className={sidebar ? 'min-h-11 w-full justify-start gap-2 [-webkit-app-region:no-drag]' : undefined}
        onClick={() => (readonly ? setHistory(true) : guardWorkspaceChange(owner, () => void open()))}
      >
        <AssistantAvatar business={business.id} profile={assistant} owner={owner} ctx={ctx} size={readonly||!sidebar?24:32} kind={readonly?'past':sidebar?'current':'byline'}/>
        <span className="truncate">{sidebar ? business.name : label}</span>
        {sidebar && (
          <span className="ml-auto shrink-0 text-xs text-muted-foreground">
            {readonly ? '只读' : assistant?.name?.slice(0, 6) || '业务会话'}
          </span>
        )}
      </Button>
      {!sidebar && !readonly && (
        <Button variant="link" size="sm" onClick={() => setHistory(true)}>
          查看历史
        </Button>
      )}
      {history && <ReadOnlyHistory key={key + business.id} {...props} close={() => setHistory(false)} />}
      {error && (
        <p role="alert" className="text-xs">
          {error}{' '}
          <Button
            size="sm"
            variant="link"
            onClick={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH))}
          >
            业务与主题
          </Button>
        </p>
      )}
    </div>
  )
}
