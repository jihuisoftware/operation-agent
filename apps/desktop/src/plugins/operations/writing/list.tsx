import { Button, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { useWorkRemoval } from '../recycle-controls'
import { $workspaces, ownerKey, scopeKey } from '../workspace-state'

import { locallySavedDrafts } from './journal'
import { openWriter, writingPath } from './navigation'
import { base } from './types'
import { draftListRevision } from './workspace'
interface Summary {
  id: string
  title: string
  updated: string
  revision: number
  local?: boolean
  content_id?: string
  article_id?: string
  edit_number?: number
  origin_title?: string
  copied_from?: string
}

function draftLabel(row: Summary) {
  if (row.local) {return '本机暂存'}
  const label = row.article_id ? '编辑草稿' : row.copied_from ? '副本' : ''

  if (!label) {return ''}

  return [label + ' ' + (row.edit_number ?? row.id.slice(-6)), row.origin_title && '来自《' + row.origin_title + '》'].filter(Boolean).join(' · ')
}

interface Props {
  ctx: PluginContext
  compact?: boolean
  selected?: string | null
}

export function WritingList({ ctx, compact, selected }: Props) {
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const scopeId = scope && scopeKey(owner, scope)
  const [local, setLocal] = useState<Summary[]>([])
  const updates = useValue(draftListRevision)

  const [rows, setRows] = useState<Summary[] | null>(null),
    [error, setError] = useState(''),
    [before, setBefore] = useState(''),
    [next, setNext] = useState(''),
    [revision, setRevision] = useState(0),
    [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    void ctx
      .rest<{ items: Summary[]; next?: string }>(`${base}?before=${encodeURIComponent(before)}`)
      .then(value => {
        if (live) {
          setRows(value.items)
          setNext(value.next || '')
          setError('')
        }
      })
      .catch(reason => {
        if (live) {
          setError(String(reason))
        }
      })

    return () => {
      live = false
    }
  }, [ctx, before, revision, updates, scopeId])

  useEffect(() => {
    let live = true

    if (scopeId && !before) {
      void locallySavedDrafts(scopeId)
        .then(values => {
          if (live) {setLocal(values)}
        })
        .catch(() => {
          if (live) {setLocal([])}
        })
    }

    return () => {
      live = false
    }
  }, [scopeId, before, updates, revision])

  const visible =
    before || !local.length
      ? rows
      : [...(rows || []), ...local.filter(item => !rows?.some(row => row.id === item.id))].sort((a, b) =>
          b.updated.localeCompare(a.updated)
        )

  const open = (row: Summary) =>
    host.navigate(writingPath((row.local ? 'new=' : 'draft=') + encodeURIComponent(row.id)))

  const removal = useWorkRemoval(ctx, scope, () => setBefore(''))

  const copyDraft = async (row: Summary) => {
    setBusy(true)

    try {
      const result = await ctx.rest<{ id: string }>(base, {
        method: 'POST',
        body: {
          copy_from: row.id,
          request_id: crypto.randomUUID()
        }
      })

      draftListRevision.set(draftListRevision.get() + 1)
      host.navigate(writingPath(`draft=${result.id}`))
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  if (compact)
    {return (
      <nav aria-label="创作草稿" className="space-y-1 p-2">
        <div className="flex items-center justify-between px-2 py-1">
          <h2 className="text-xs font-medium text-muted-foreground">最近草稿</h2>
          <Button
            aria-label="新建文章"
            onClick={() => {
              setBefore('')
              openWriter()
            }}
            size="icon-xs"
            title="新建文章"
            variant="ghost"
          >
            ＋
          </Button>
        </div>
        {error && <p role="alert">{error}</p>}
        {visible?.map(row => (
          <button
            aria-current={row.id === selected ? 'page' : undefined}
            className="block w-full rounded px-3 py-2 text-left hover:bg-muted/50 aria-[current=page]:bg-secondary"
            key={row.id}
            onClick={() => open(row)}
          >
            <span className="block truncate text-sm font-medium">{row.title || '未命名草稿'}</span>
            <span className="block truncate text-xs text-muted-foreground">{draftLabel(row)}</span>
            <time className="text-xs text-muted-foreground" dateTime={row.updated}>
              {new Date(row.updated).toLocaleString('zh-CN')}
            </time>
          </button>
        ))}
        {next && (
          <Button onClick={() => setBefore(next)} variant="ghost">
            更早草稿
          </Button>
        )}
        {before && (
          <Button onClick={() => setBefore('')} variant="ghost">
            返回最新
          </Button>
        )}
      </nav>
    )}

  return (
    <main className="mx-auto w-full max-w-4xl space-y-8 px-6 py-8 sm:px-10">
      <header className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold tracking-tight">写作草稿</h1>
        <Button onClick={() => openWriter()}>新建文章</Button>
      </header>
      {removal.notice}
      <section aria-label="最近草稿">
        <div className="flex items-center justify-between border-b pb-2">
          <h2 className="font-medium">最近草稿</h2>
          <Button onClick={() => setRevision(n => n + 1)} size="sm" variant="ghost">
            刷新
          </Button>
        </div>
        {error && <p role="alert">{error}</p>}
        {visible?.map(row => (
          <article className="flex flex-wrap items-center gap-2 border-b py-4" key={row.id}>
            <button className="mr-auto min-w-0 flex-1 text-left" onClick={() => open(row)}>
              <span className="block truncate font-medium hover:underline">{row.title || '未命名草稿'}</span>
              <span className="text-xs text-muted-foreground">
                {new Date(row.updated).toLocaleString('zh-CN')}
                {draftLabel(row) && ' · ' + draftLabel(row)}
              </span>
            </button>
            <Button disabled={busy || row.local} onClick={() => void copyDraft(row)} size="sm" variant="ghost">
              另存副本
            </Button>
            {row.local
              ? removal.localButton(row.id, row.title)
              : removal.button(
                  [{ kind: 'draft', id: row.id, revision: row.revision }],
                  '删除草稿：' + (row.title || '未命名草稿'),
                  busy
                )}
          </article>
        ))}
        {!error && !visible?.length && (
          <p className="py-12 text-center text-sm text-muted-foreground">{rows ? '暂无草稿' : '正在读取草稿…'}</p>
        )}
        {next && <Button onClick={() => setBefore(next)}>更早草稿</Button>}
        {before && (
          <Button onClick={() => setBefore('')} variant="ghost">
            返回最新
          </Button>
        )}
      </section>
    </main>
  )
}
