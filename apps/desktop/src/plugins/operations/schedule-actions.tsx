import { Button, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { localInput } from './content-version-actions'
import type { RecordRow } from './types'

interface Props {
  ctx: PluginContext
  row: RecordRow
  refresh: () => Promise<unknown>
}

function target(row: RecordRow) {
  const release = row.release as { revision: number; publish_at?: string }

  return { expected_revision: release.revision, content_revision: row.content_revision }
}

export function PublishNow({ ctx, row, refresh }: Props) {
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')

  async function publish() {
    setBusy(true)
    setNotice('')

    try {
      const result = await ctx.rest<{detail?: string}>(`/content/${encodeURIComponent(row.id)}/publish-now`, {
        method: 'POST', timeoutMs: 1_800_000, body: target(row)
      })

      setNotice(result.detail || '已请求发布，可在发布记录中查看进度')
      await refresh()
    } catch (error) { setNotice(String(error)) } finally { setBusy(false) }
  }

  return <div className="text-right">
    <Button disabled={busy || !!row.material_problem} onClick={() => void publish()} size="sm">{busy ? '正在请求发布…' : '立即发布'}</Button>
    {notice && <p className="text-sm" role="status">{notice}</p>}
  </div>
}

export function Reschedule({ ctx, row, refresh }: Props) {
  const [original, setOriginal] = useState<ReturnType<typeof target> | null>(null)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function save() {
    setBusy(true)
    setError('')

    try {
      await ctx.rest(`/content/${encodeURIComponent(row.id)}/reschedule`, {
        method: 'POST', body: { ...original, publish_at: new Date(value).toISOString() }
      })
      setOriginal(null)
      await refresh()
    } catch (reason) { setError(String(reason)) } finally { setBusy(false) }
  }

  if (!original) {return <Button onClick={() => {
    const release = row.release as { publish_at?: string }
    setValue(release.publish_at ? localInput(release.publish_at) : '')
    setError('')
    setOriginal(target(row))
  }} variant="outline">修改排期时间</Button>}

  return <form className="flex flex-wrap items-center gap-2" onSubmit={event => { event.preventDefault(); void save() }}>
    <label>发布时间（本地时间）<Input disabled={busy} onChange={event => setValue(event.target.value)} required type="datetime-local" value={value} /></label>
    <Button disabled={busy || !value} type="submit">保存排期</Button>
    <Button disabled={busy} onClick={() => setOriginal(null)} type="button" variant="ghost">取消修改</Button>
    {error && <p role="alert">{error}</p>}
  </form>
}
