import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  type PluginContext
} from '@hermes/plugin-sdk'
import { useEffect, useMemo, useRef, useState } from 'react'

import { reviewError } from './publication-conflict'
import type { RecordRow } from './types'

interface Change {
  id: string
  previous_title: string
  title: string
  previous: string
  current: string
  was_incomplete: boolean
}

interface Comparison {
  review: string
  request_id: string
  issued: number
  changes: Change[]
}

interface Props {
  ctx: PluginContext
  row: RecordRow
  refresh: () => Promise<unknown>
}

interface ReviewProps {
  preview: Comparison
  title: string
  busy: boolean
  cancel: () => void
  save: () => void
}

// Only collapse identical edges. All changes, including those between the first
// and last edit, stay visible even on long documents.
function difference(item: Change) {
  const left = Array.from(item.previous)
  const right = Array.from(item.current)
  const length = Math.min(left.length, right.length)
  let start = 0
  let end = 0

  while (start < length && left[start] === right[start]) {
    start++
  }

  while (end < length - start && left[left.length - 1 - end] === right[right.length - 1 - end]) {
    end++
  }

  const before = left.slice(0, start)
  const after = left.slice(left.length - end)

  return {
    before,
    after,
    removed: left.slice(start, left.length - end).join(''),
    added: right.slice(start, right.length - end).join('')
  }
}

function Editions({ item }: { item: Change }) {
  const [full, setFull] = useState(false)
  const { before, after, removed, added } = useMemo(() => difference(item), [item])
  const long = before.length > 100 || after.length > 100
  const prefix = (!full && before.length > 100 ? '…' : '') + (full ? before : before.slice(-100)).join('')
  const suffix = (full ? after : after.slice(0, 100)).join('') + (!full && after.length > 100 ? '…' : '')

  return (
    <section className="min-h-0 space-y-2 overflow-y-auto">
      <h3 className="break-words font-medium">{item.title}</h3>
      {item.previous_title !== item.title && <p>原题 · {item.previous_title}</p>}
      {long && (
        <Button onClick={() => setFull(!full)} size="sm" variant="link">
          {full ? '收起相同段落' : '展开完整正文'}
        </Button>
      )}
      {!removed && !added && <p className="text-sm text-muted-foreground">两版正文相同，请核对标题和完整性。</p>}
      <div className="grid gap-4 text-sm sm:grid-cols-2">
        <div className="min-w-0">
          <p className="mb-1 text-muted-foreground">引用时{item.was_incomplete ? '（原文不完整）' : ''}</p>
          <p aria-label="引用时的正文" className="whitespace-pre-wrap break-words">
            {prefix}
            {removed && <del className="bg-destructive/10">{removed}</del>}
            {suffix}
          </p>
        </div>
        <div className="min-w-0">
          <p className="mb-1 text-muted-foreground">补全后</p>
          <p aria-label="补全后的正文" className="whitespace-pre-wrap break-words">
            {prefix}
            {added && <ins className="bg-primary/10 font-medium">{added}</ins>}
            {suffix}
          </p>
        </div>
      </div>
    </section>
  )
}

function SourceReview({ preview, title, busy, cancel, save }: ReviewProps) {
  const [index, setIndex] = useState(0)
  const [checked, setChecked] = useState<string[]>([])
  const item = preview.changes[index]
  const total = preview.changes.length
  const complete = preview.changes.every(row => checked.includes(row.id))

  return (
    <Dialog
      onOpenChange={open => {
        if (!open && !busy) {
          cancel()
        }
      }}
      open
    >
      <DialogContent bodyClassName="flex max-h-[85vh] flex-col gap-4" className="max-w-3xl" showCloseButton={!busy}>
        <DialogHeader>
          <DialogTitle>核对补全的来源</DialogTitle>
          <DialogDescription>
            《{title}》的标题、正文和配图将保持不变。更新引用后保留旧版本，新版需重新人工审核。不会自动排期或发布。
          </DialogDescription>
        </DialogHeader>
        <div className="flex items-center justify-between gap-2">
          <Button disabled={busy || index === 0} onClick={() => setIndex(index - 1)} size="sm" variant="outline">
            上一条
          </Button>
          <span className="text-sm text-muted-foreground" role="status">
            第 {index + 1} / {total} 条 · 已核对 {checked.length} 条
          </span>
          <Button
            disabled={busy || index === total - 1}
            onClick={() => setIndex(index + 1)}
            size="sm"
            variant="outline"
          >
            下一条
          </Button>
        </div>
        <Editions item={item} key={item.id} />
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            checked={checked.includes(item.id)}
            disabled={busy}
            onCheckedChange={yes =>
              setChecked(old => (yes === true ? [...old, item.id] : old.filter(id => id !== item.id)))
            }
          />
          我已对照此条来源，同意改用补全后的正文
        </label>
        <DialogFooter>
          <Button disabled={busy} onClick={cancel} variant="ghost">
            取消
          </Button>
          <Button disabled={busy || !complete} onClick={save}>
            {busy ? '更新中…' : '更新引用并退回待审核'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function SourceRefresh({ ctx, row, refresh }: Props) {
  const [preview, setPreview] = useState<Comparison>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)

  useEffect(() => {
    setPreview(undefined)
    setBusy(false)
    setError('')

    return () => active.current?.abort()
  }, [ctx])

  useEffect(() => {
    if (!preview) {
      return
    }

    const timer = setTimeout(
      () => {
        setPreview(undefined)
        setError('核对已超时，请重新读取来源')
      },
      Math.max(0, (preview.issued + 900) * 1000 - Date.now())
    )

    return () => clearTimeout(timer)
  }, [preview])

  async function request(item?: Comparison) {
    if (active.current && !active.current.signal.aborted) {
      return
    }

    const task = new AbortController()
    active.current = task
    setBusy(true)
    setError('')
    const url = '/content/' + encodeURIComponent(row.id) + '/source-refresh'

    const binding = {
      content_revision: row.content_revision,
      version: row.policy_version,
      expected_release_revision: (row.release as { revision: number } | undefined)?.revision ?? 0
    }

    try {
      if (!item) {
        const result = await ctx.rest<Comparison>(url, { method: 'POST', body: { ...binding, action: 'preview' } })

        if (task.signal.aborted) {
          return
        }

        if (!result.changes?.length || !result.review) {
          throw Error('来源已变化，请刷新后重新核对')
        }

        setPreview(result)

        return
      }

      const result = await ctx.rest<{ id: string; changed: number }>(url, {
        method: 'POST',
        body: {
          ...binding,
          action: 'apply',
          issued: item.issued,
          request_id: item.request_id,
          review: item.review,
          confirmed: item.changes.map(change => change.id)
        }
      })

      if (task.signal.aborted) {
        return
      }

      if (result.id !== row.id || result.changed !== item.changes.length) {
        throw Error('结果未确认，请刷新后核对原稿')
      }

      setPreview(undefined)
      await refresh()
    } catch (reason) {
      if (!task.signal.aborted) {
        setPreview(undefined)
        setError(reviewError(reason))
      }
    } finally {
      if (!task.signal.aborted) {
        active.current = null
        setBusy(false)
      }
    }
  }

  return (
    <div className="space-y-2">
      <Button disabled={busy} onClick={() => void request()} size="sm" variant="outline">
        {busy && !preview ? '读取中…' : '核对补全的来源'}
      </Button>
      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
      {preview && (
        <SourceReview
          busy={busy}
          cancel={() => setPreview(undefined)}
          preview={preview}
          save={() => void request(preview)}
          title={String(row.title)}
        />
      )}
    </div>
  )
}
