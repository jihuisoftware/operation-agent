import { Button, formatTimestampMinute, host, type PluginContext } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useState } from 'react'

import { AssetImage } from './asset-image'
import { ContentReview } from './content-review'
import { versionRequest } from './content-version-actions'
import { ImageStudio } from './image-studio'
import { ActionManager } from './management'
import type { RecordRow } from './types'
import { openWriter } from './writing/navigation'

interface Detail { content: RecordRow; sources: RecordRow[]; assets: RecordRow[]; action?: RecordRow }

export function ContentPreview({ ctx, identity, publication, refresh, snapshotKey, embedded = false, showApprove = true }: { ctx: PluginContext; identity: string; publication: boolean; snapshotKey?: string; embedded?: boolean; showApprove?: boolean; refresh: () => Promise<unknown> }) {
  const [data, setData] = useState<Detail | null>(null)
  const [error, setError] = useState('')
  const [visualOpen, setVisualOpen] = useState(false)
  const [newVersion, setNewVersion] = useState('')
  const [revision, setRevision] = useState(0)
  const changed = useCallback(async () => { setRevision(value => value + 1); await refresh() }, [refresh])
  useEffect(() => {
    let disposed = false
    void ctx.rest<Detail>(publication ? `/content/publications/${encodeURIComponent(identity)}` : `/content/${encodeURIComponent(identity)}/details`)
      .then(value => { if (!disposed) { setData(value); setError('') } })
      .catch(reason => { if (!disposed) { setError(String(reason)) } })

    return () => { disposed = true }
  }, [ctx, identity, publication, revision, snapshotKey])

  const cited = data?.sources.filter(source => (data.content.source_ids as string[] || []).includes(source.id)) ?? []
  return <div className="space-y-4">
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p>正在读取完整稿件…</p>}
    {data && <>
      {!embedded && <h3 className="font-semibold">{String(data.content.title || '发布稿件')}</h3>}
      <p className="text-sm">目标账号：{String(data.content.target_account || '请先确认发布账号')} · <ManuscriptTime row={data.content} /></p>
      <p className="whitespace-pre-wrap break-words text-sm text-muted-foreground">{String(data.content.body || '')}</p>
      <div className="grid gap-3 sm:grid-cols-2">{((data.content.asset_ids || []) as string[]).map(id => <AssetImage ctx={ctx} id={id} key={id} />)}</div>

      {data.content.cover_error ? <p role="status">待补封面 · {String(data.content.cover_error)}</p> : null}
      <details onToggle={event => setVisualOpen(event.currentTarget.open)}><summary className="cursor-pointer">杂志组图 · AI 主视觉与信息图</summary>
        {visualOpen && <ImageStudio apply={async job => {
          const result = await ctx.rest<{ id: string }>(`/visual-sets/${encodeURIComponent(job)}/apply`, { method: 'POST', body: versionRequest(data.content, {}) })
          setNewVersion(result.id); await changed()
        }} ctx={ctx} identity={data.content.id} kind="content" prepare={async () => ({ content_revision: data.content.content_revision })} />}
        {newVersion && <Button onClick={() => host.navigate(`/content?tab=drafts&record=${newVersion}`)} variant="link">查看新待审版本</Button>}
      </details>
      <ContentReview showApprove={showApprove} ctx={ctx} refresh={changed} row={data.content} />
      {data.action && <ActionManager ctx={ctx} onError={setError} refresh={changed} rows={[data.action]} />}
      {!embedded && data.content.id && <Button onClick={() => openWriter(data.content.id)} variant="outline">编辑内容</Button>}
      {typeof data.content.parent_content_id === 'string' && <Button onClick={() => host.navigate(`/content?tab=drafts&record=${encodeURIComponent(String(data.content.parent_content_id))}`)} variant="link">查看上一版本</Button>}
      {cited.length > 0 && <details><summary className="cursor-pointer">引用来源</summary>
        {cited.map(row => <p className="break-all text-sm" key={row.id}>{String(row.title || row.id)}{row.url ? ' · ' + row.url : ''}</p>)}
      </details>}
    </>}
  </div>
}

function ManuscriptTime({ row }: { row: RecordRow }) {
  const created = row.created
  if (typeof created === 'string' && /[T ]\d{2}:\d{2}/.test(created) && Number.isFinite(Date.parse(created))) {
    return <>稿件时间：<time dateTime={created}>{formatTimestampMinute(created)}</time></>
  }
  return <>依据日期：{String(row.day || '未记录')}</>
}
