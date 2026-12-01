import {
  Button, type CronBlueprintOwner, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
  DialogTrigger, host, type PluginContext
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type OperationScope, ownerKey, scopePath } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  scope: OperationScope
  label: string
  archived: boolean
}

interface Chat { id: string; session_id: string; title: string; updated_at: number }
interface Listing { archived: boolean; items: Chat[] }
interface History { items: { role: string; content: unknown }[]; more: boolean }

async function ownerRoute(owner: CronBlueprintOwner) {
  const routes = await host.profileRoutes()

  const route = routes.find(r => (owner.connectionId ? r.connectionId === owner.connectionId : r.primary) &&
    r.profile === (owner.profile || 'default'))

  if (!route) {throw new Error('找不到此主题所属的连接和配置空间')}

  return route
}

function historyText(content: unknown): string {
  if (typeof content === 'string') {return content}

  if (Array.isArray(content)) {return content.map(part => typeof part?.text === 'string' ? part.text : '').filter(Boolean).join('\n')}

  return ''
}

function ChatList({ ctx, owner, scope, archived, label, close }: Props & { close: () => void }) {
  const path = scopePath('/topic-chats', scope)
  const [data, setData] = useState<Listing>()
  const [history, setHistory] = useState<{ chat: Chat; page: number; data: History }>()
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState(false)
  const locked = useRef(false)
  const mounted = useRef(false)
  const requestId = useRef(crypto.randomUUID())

  // eslint-disable-next-line no-restricted-syntax -- lifetime guard for async navigation after the dialog closes
  useEffect(() => {
    mounted.current = true

    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    let active = true
    ctx.rest<Listing>(path, { owner }).then(result => {
      if (active) { setData(result); setError('') }
    }).catch(reason => { if (active) {setError(String(reason))} })

    return () => { active = false }
  }, [ctx, owner, path, reload])

  async function act(chat?: Chat, page = 0) {
    if (locked.current) {return}
    locked.current = true
    setBusy(true)
    setError('')

    try {
      const recordPath = '/topic-chats/' + encodeURIComponent(chat?.id || '')

      if (chat && !archived && !data?.archived) {
        const current = await ctx.rest<Chat & { archived: boolean }>(scopePath(recordPath, scope), { owner })

        if (!mounted.current) {return}
        chat = current

        if (!current.archived) {
          const route = await ownerRoute(owner)

          if (mounted.current) {await host.openSession(current.session_id, { route, profile: route.profile })}

          if (mounted.current) {close()}

          return
        }

        setData(previous => previous && { ...previous, archived: true })
      }

      if (chat) {
        const record = await ctx.rest<History>(scopePath(recordPath + '/history?offset=' + page * 100, scope), { owner })

        if (mounted.current) {setHistory({ chat, page, data: record })}

        return
      }

      const route = await ownerRoute(owner)

      if (!mounted.current) {return}
      const folder = await ctx.rest<{folder?: string; problem?: string}>(
        scopePath('/business-folder',scope), {owner})
      if (!mounted.current) return
      if (folder.problem) throw new Error(folder.problem)
      await host.newChat(route, { firstMessage: { ...(folder.folder && { cwd: folder.folder }), requestId: requestId.current,
        origin: { label, pluginId: 'operations', preparePath: scopePath('/topic-chats/prepare', scope) } } })

      if (mounted.current) {close()}
    } catch (reason) {
      if (mounted.current) {setError(String(reason))}
    } finally {
      locked.current = false

      if (mounted.current) {setBusy(false)}
    }
  }

  return <div className="min-h-0 space-y-3 overflow-auto">
    {error && <p role="alert">{error} <Button onClick={() => setReload(n => n + 1)} variant="link">刷新列表</Button></p>}
    {history ? <>
      <Button onClick={() => setHistory(undefined)} variant="link">返回主题对话</Button>
      <h3>{history.chat.title}</h3>
      {history.data.items.map((message, index) => <p className="whitespace-pre-wrap" key={index}>
        <strong>{message.role === 'user' ? '用户' : '助手'}</strong> {historyText(message.content)}
      </p>)}
      {history.data.more && <Button disabled={busy} onClick={() => void act(history.chat, history.page + 1)}>较早消息</Button>}
      {history.page > 0 && <Button disabled={busy} onClick={() => void act(history.chat, history.page - 1)}>较新消息</Button>}
    </> : <>
      {!data && !error && <p role="status">正在读取对话…</p>}
      {data && !archived && !data.archived && <Button disabled={busy} onClick={() => void act()}>新建对话</Button>}
      {data && !data.items.length && <p>这个主题还没有对话。</p>}
      {data?.items.map(chat => <div className="flex items-center justify-between gap-2" key={chat.id}>
        <Button disabled={busy} onClick={() => void act(chat)} variant="link">{chat.title}</Button>
        <time>{new Date(chat.updated_at * 1000).toLocaleString('zh-CN')}</time>
      </div>)}
    </>}
  </div>
}

export function TopicChats(props: Props) {
  const [open, setOpen] = useState(false)

  return <Dialog onOpenChange={setOpen} open={open}>
    <DialogTrigger asChild><Button size="sm" variant="ghost">主题对话</Button></DialogTrigger>
    <DialogContent><DialogHeader><DialogTitle>主题对话</DialogTitle><DialogDescription>{props.label}</DialogDescription></DialogHeader>
      {open && <ChatList {...props} close={() => setOpen(false)} key={JSON.stringify([ownerKey(props.owner), props.scope.business_id, props.scope.topic_id])} />}
    </DialogContent>
  </Dialog>
}
