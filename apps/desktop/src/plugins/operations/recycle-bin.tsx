import { Button, host, useValue, type PluginContext, formatTimestampMinute } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { localBin } from './writing/journal'
import { draftListRevision } from './writing/workspace'
import { materialNames, type MaterialKind } from './material-removal'
import { DeleteIcon } from './delete-icon'
import { endpoint } from './recycle-controls'
import { loadWorkspaces, ownerKey } from './workspace-state'
import { WORKSPACES_PATH } from './workspace-navigation'

const kinds = { materials: '运营资料', local: '本机草稿', business: '业务', topic: '主题', works: '作品' }
interface Removed {
  id: string
  name: string
  kind: keyof typeof kinds
  material?: MaterialKind
  expires: string
  business_name?: string
  topic_name?: string
  purging?: boolean
  created: string
}
interface RecordRow {
  topic: string
  action: string
  title: string
  created: string
  business_name: string
  topic_name: string
}
interface Listing {
  items: Removed[]
  records: RecordRow[]
}
export function RecycleBin({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  const [data, setData] = useState<Listing>()
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [pending, setPending] = useState('')
  const [busy, setBusy] = useState(false)
  const [version, reload] = useState(0)
  useEffect(() => {
    let live = true
    setData(undefined)
    void Promise.allSettled([ctx.rest<Listing>(endpoint, { owner }), localBin(ownerKey(owner), 'list')]).then(
      ([server, local]) => {
        if (!live) return
        const remote = server.status === 'fulfilled' ? server.value : { items: [], records: [] }
        setData({ ...remote, items: [...remote.items, ...(local.status === 'fulfilled' ? local.value : [])] })
        setError(
          server.status === 'rejected'
            ? String(server.reason)
            : local.status === 'rejected'
              ? '本机草稿暂时无法读取'
              : ''
        )
      }
    )
    return () => {
      live = false
    }
  }, [ctx, owner, version])
  async function submit(item: Removed, purge: boolean) {
    if (busy || ownerKey(owner) !== ownerKey(host.state.requestOwner.get())) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      if (item.kind === 'local') {
        await localBin(ownerKey(owner), purge ? 'purge' : 'restore', item.id)
        draftListRevision.set(draftListRevision.get() + 1)
      } else
        await ctx.rest(endpoint, {
          owner,
          method: 'POST',
          body: { id: item.id, action: purge ? 'purge' : 'restore', confirmed: purge }
        })
      if (ownerKey(owner) !== ownerKey(host.state.requestOwner.get())) return
      if (item.kind === 'business' || item.kind === 'topic') await loadWorkspaces(ctx, owner)
      setMessage(
        purge
          ? '已彻底删除。'
          : item.kind === 'materials'
            ? item.material === 'dataset'
              ? '数据集已恢复，请核对权限后重新启用。'
              : '资料已恢复。'
            : item.kind === 'works' || item.kind === 'local'
              ? '作品已恢复，原排期不会恢复。'
              : '已恢复，运营保持暂停。可到业务管理中检查计划。'
      )
      setPending('')
      reload(n => n + 1)
    } catch (reason) {
      setError(String(reason).replace(/^Error:\s*/, ''))
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="mx-auto h-full max-w-3xl space-y-5 overflow-auto p-5 text-sm">
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold">回收站</h1>
        <Button variant="ghost" onClick={() => host.navigate(WORKSPACES_PATH)}>
          管理业务
        </Button>
        <Button variant="ghost" onClick={() => host.navigate('/operations/preferences')}>
          返回设置
        </Button>
      </header>
      <p className="text-muted-foreground">
        删除后保留 30 天。先恢复业务，再恢复单独删除的主题、作品或资料。恢复不会重新开启运营或恢复排期。
      </p>
      {message && <p role="status">{message}</p>}
      {error && (
        <div role="alert">
          {error}
          <Button variant="link" onClick={() => reload(n => n + 1)}>
            刷新
          </Button>
        </div>
      )}
      {!data && !error && <p role="status">正在读取回收站…</p>}
      {data && !error && !data.items.length && <p>回收站是空的</p>}
      <fieldset disabled={busy} className="divide-y">
        {data?.items.map(item => (
          <article key={item.id} className="space-y-2 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="mr-auto min-w-0 break-words">
                <h2 className="font-medium">
                  {item.material ? materialNames[item.material] : kinds[item.kind]} · {item.name}
                </h2>
                <p className="text-xs text-muted-foreground">
                  {item.kind !== 'business' && item.business_name && (
                    <span>
                      {item.business_name}
                      {(item.kind === 'works' || item.kind === 'materials') && item.topic_name
                        ? ' / ' + item.topic_name
                        : ''}{' '}
                      ·{' '}
                    </span>
                  )}
                  {formatTimestampMinute(item.created)} 删除 · {formatTimestampMinute(item.expires)} 到期
                </p>
              </div>
              <Button disabled={!!item.purging} size="sm" variant="outline" onClick={() => void submit(item, false)}>
                恢复
              </Button>
              <DeleteIcon label={'彻底删除：' + item.name} onClick={() => setPending(item.id)} />
            </div>
            {pending === item.id && (
              <section className="space-y-2 border-l-2 border-destructive pl-3">
                <p>
                  永久删除「{item.name}」
                  {item.kind === 'topic' || item.kind === 'business' ? '和其下单独放进回收站的所有内容' : ''}
                  ？删除后无法恢复。发布记录、平台账号和工作文件夹会保留。
                </p>
                <Button size="sm" variant="outline" onClick={() => setPending('')}>
                  取消
                </Button>
                <Button size="sm" variant="destructive" onClick={() => void submit(item, true)}>
                  确认彻底删除
                </Button>
              </section>
            )}
          </article>
        ))}
      </fieldset>
      {!!data?.records.length && (
        <details>
          <summary className="cursor-pointer">已移除业务和主题的发布记录（{data.records.length}）</summary>
          {data.records.map(r => (
            <p key={r.topic + r.action} className="py-2">
              {r.business_name} / {r.topic_name} · {r.title} · {formatTimestampMinute(r.created)}
            </p>
          ))}
        </details>
      )}
    </main>
  )
}
