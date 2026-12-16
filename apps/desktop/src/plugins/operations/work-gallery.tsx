import { Button, host, useValue, type PluginContext, formatTimestampMinute } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { useWorkRemoval, recyclePath, type WorkTarget } from './recycle-controls'
import { AssetImage } from './asset-image'
import { contentStatus, type Summary } from './content-library'
import { Problem } from './simple-problem'
import { base } from './writing/types'
import { locallySavedDrafts } from './writing/journal'
import { writingPath } from './writing/navigation'
import { $workspaces, ownerKey, scopeKey, scopePath } from './workspace-state'

interface Draft {
  id: string
  title: string
  updated: string
  content_id?: string
  revision?: number
  article_id?: string
  local?: boolean
  cover_asset_id?: string
}
interface Page {
  content?: Summary[]
  next?: string
}
interface DraftPage {
  items: Draft[]
  next?: string
}
interface Work {
  id: string
  title: string
  time: string
  status: string
  asset?: string
  path: string
  draft?: Draft
}
interface Cursor {
  content?: string
  writing?: string
}

function article(row: Summary): Work {
  const action = row.publication_action_id
  const tab = action
    ? 'published'
    : ['scheduled', 'waiting_slot'].includes(row.release?.state || '')
      ? 'pending'
      : 'drafts'
  const record = String(action || row.id)
  return {
    id: row.id,
    title: row.title || '未命名作品',
    status: contentStatus(row),
    time: row.created,
    asset: row.asset_ids?.[0],
    path: '/content?' + new URLSearchParams({ tab, record })
  }
}
export function works(content: Summary[], drafts: Draft[]) {
  const items = new Map(content.map(c => [c.id, article(c)]))
  for (const draft of [...drafts].sort((a, b) => b.updated.localeCompare(a.updated))) {
    const key = draft.article_id || draft.content_id || 'writing:' + draft.id
    const match = items.get(key)
    if (match?.draft) continue
    if (match) {
      match.draft = draft
      match.asset ||= draft.cover_asset_id
      continue
    }
    items.set(key, {
      id: key,
      title: draft.title || '未命名草稿',
      time: draft.updated,
      asset: draft.cover_asset_id,
      status: draft.local ? '本机暂存' : draft.content_id ? '有提交记录' : '草稿',
      draft,
      path: ''
    })
  }
  return Array.from(items.values()).sort((a, b) => b.time.localeCompare(a.time))
}

function target(row: Work): WorkTarget[] {
  if (row.path) return [{ kind: 'content', id: row.id }]
  if (row.draft && !row.draft.local) return [{ kind: 'draft', id: row.draft.id, revision: row.draft.revision }]
  return []
}

export function WorkGallery({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const [content, setContent] = useState<Summary[]>([])
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [next, setNext] = useState<Cursor>()
  const [page, setPage] = useState<Cursor>({ content: '0', writing: '' })
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    setBusy(true)
    setError('')
    const load = async () => {
      const initial = page.content === '0'
      const [posts, copies, local] = await Promise.all([
        page.content
          ? ctx.rest<Page>('/library/content?compact=true&before=' + encodeURIComponent(page.content))
          : undefined,
        page.writing !== undefined
          ? ctx.rest<DraftPage>(base + '?before=' + encodeURIComponent(page.writing))
          : undefined,
        initial && scope ? locallySavedDrafts(scopeKey(owner, scope)).catch(() => []) : []
      ])
      if (!live) return
      setContent(old => [...(initial ? [] : old), ...(posts?.content ?? [])])
      const incoming = copies?.items ?? []
      setDrafts(old => [...(initial ? [] : old), ...incoming, ...local.filter(d => !incoming.some(r => r.id === d.id))])
      setNext(
        posts?.next || copies?.next
          ? { content: posts?.next || undefined, writing: copies?.next || undefined }
          : undefined
      )
    }
    void load()
      .catch(e => {
        if (live) setError(String(e))
      })
      .finally(() => {
        if (live) setBusy(false)
      })
    return () => {
      live = false
    }
  }, [ctx, page, scope, owner])
  const [selection, select] = useState<string[] | null>(null)
  const refresh = () => {
    select(null)
    setPage({ content: '0', writing: '' })
  }
  const removal = useWorkRemoval(ctx, scope, refresh)
  const rows = works(content, drafts)
  const selected = rows.filter(row => selection?.includes(row.id)).flatMap(target)
  function open(row: Work, draft?: Draft) {
    if (draft) host.navigate(writingPath((draft.local ? 'new=' : 'draft=') + encodeURIComponent(draft.id)))
    else if (scope) host.navigate(scopePath(row.path, scope))
  }
  return (
    <section aria-label="全部作品" className="space-y-4 px-4 pb-5">
      <div className="flex flex-wrap items-center gap-2">
        {rows.length > 0 && (
          <Button variant="outline" size="sm" onClick={() => select(selection ? null : [])}>
            {selection ? '取消多选' : '多选'}
          </Button>
        )}
        {selection && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              select(
                rows
                  .filter(r => target(r).length)
                  .slice(0, 100)
                  .map(r => r.id)
              )
            }
          >
            全选当前作品（最多 100 件）
          </Button>
        )}
        {selection && <span className="text-sm text-muted-foreground">已选 {selected.length} 件</span>}
        {selection && removal.button(selected, '删除所选（' + selected.length + '）', busy)}
        <Button className="ml-auto" variant="ghost" size="sm" onClick={() => host.navigate(recyclePath)}>
          回收站
        </Button>
      </div>
      {removal.notice}
      {error && <Problem error={error} />}
      {busy && <p role="status">正在整理作品…</p>}
      {!busy && !error && !rows.length && (
        <p className="text-muted-foreground">还没有作品。点「新建作品」自己写，或让助手试写一篇。</p>
      )}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,13rem),1fr))] gap-5">
        {rows.map(row => (
          <article key={row.id} className="relative min-w-0">
            {selection && target(row).length > 0 && (
              <label className="flex items-center gap-2 pb-2 text-sm">
                <input
                  aria-label={'选择' + row.title}
                  type="checkbox"
                  checked={selection.includes(row.id)}
                  disabled={selection.length >= 100 && !selection.includes(row.id)}
                  onChange={e =>
                    select(e.target.checked ? [...selection, row.id] : selection.filter(id => id !== row.id))
                  }
                />
                选择
              </label>
            )}
            <div className="grid aspect-[3/4] place-items-center overflow-hidden rounded-lg bg-foreground/5 text-foreground">
              {row.asset ? (
                <AssetImage className="h-full min-h-0 w-full object-cover" ctx={ctx} id={row.asset} thumbnail />
              ) : (
                <button
                  className="size-full cursor-pointer px-5"
                  onClick={() => open(row, row.path ? undefined : row.draft)}
                  type="button"
                >
                  <span className="line-clamp-4 break-words font-medium">{row.title}</span>
                </button>
              )}
            </div>
            <button
              className="group block w-full cursor-pointer space-y-1 pt-2 text-left focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => open(row, row.path ? undefined : row.draft)}
              type="button"
            >
              <h2 className="truncate font-medium group-hover:text-primary">{row.title}</h2>
              <p className="text-xs text-muted-foreground">
                {row.status} · {formatTimestampMinute(row.time)}
              </p>
            </button>
            {!selection &&
              (row.draft?.local
                ? removal.localButton(row.draft.id, row.title, true)
                : removal.button(target(row), '删除作品：' + row.title, busy, true))}
            {row.path && row.draft && (
              <Button variant="link" size="sm" onClick={() => open(row, row.draft)}>
                继续编辑草稿
              </Button>
            )}
          </article>
        ))}
      </div>
      <div className="flex gap-2">
        {next && (
          <Button variant="outline" disabled={busy} onClick={() => setPage(next)}>
            加载更多作品
          </Button>
        )}
        <Button variant="ghost" disabled={busy} onClick={refresh}>
          刷新作品
        </Button>
      </div>
    </section>
  )
}
