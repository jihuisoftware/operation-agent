import { Button, formatTimestampMinute, host, type PluginContext } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useState } from 'react'

import { AssetImage } from './asset-image'
import { ContentReview } from './content-review'
import { versionRequest } from './content-version-actions'
import { CreativeRecord } from './creative-card'
import { CreativePreview, type PreviewOptions } from './creative-preview'
import { ImageStudio } from './image-studio'
import { ActionManager } from './management'
import { PublicationMeasurements } from './publication-measurements'
import { SiteDistribution } from './site-distribution'
import { type TrainingApplication, TrainingRecord } from './training-application'
import type { RecordRow } from './types'
import { WritingFeedback } from './writing-references'
import { openWriter, scopedWritingLink } from './writing/navigation'

interface Detail {
  content: RecordRow
  sources: RecordRow[]
  assets: RecordRow[]
  action?: RecordRow
  measurement_key?: string
  training_application?: TrainingApplication
  creative_preview?: PreviewOptions
}

function useDetail(ctx: PluginContext, identity: string, publication: boolean, refresh: () => Promise<unknown>, snapshotKey?: string) {
  const [loaded, setData] = useState<{ ctx: PluginContext; identity: string; publication: boolean; detail: Detail }>()
  const data = loaded?.ctx === ctx && loaded.identity === identity && loaded.publication === publication ? loaded.detail : null
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const changed = useCallback(async () => { setRevision(value => value + 1); await refresh() }, [refresh])
  useEffect(() => {
    let disposed = false
    void ctx.rest<Detail>(publication ? `/content/publications/${encodeURIComponent(identity)}` : `/content/${encodeURIComponent(identity)}/details`)
      .then(detail => { if (!disposed) { setData({ ctx, identity, publication, detail }); setError('') } })
      .catch(reason => { if (!disposed) { setData(undefined); setError(String(reason)) } })

    return () => { disposed = true }
  }, [ctx, identity, publication, revision, snapshotKey])

  return { data, changed, error, setError }
}

export function ContentPreview({ ctx, identity, publication, refresh, snapshotKey, embedded = false, showApprove = true, publicationQueueLabel }: { ctx: PluginContext; identity: string; publication: boolean; snapshotKey?: string; embedded?: boolean; showApprove?: boolean; publicationQueueLabel?: string; refresh: () => Promise<unknown> }) {
  const { data, changed, error, setError } = useDetail(ctx, identity, publication, refresh, snapshotKey)
  const [visualOpen, setVisualOpen] = useState(false)
  const [newVersion, setNewVersion] = useState('')

  return <div className="space-y-4">
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p>正在读取完整稿件…</p>}
    {data && <>
      <ArticleByline row={data.content} />
      {data.creative_preview && !publication && <CreativePreview changed={changed} ctx={ctx}
        key={JSON.stringify([identity, data.content.content_revision, data.content.policy_version, data.content.release, data.content.asset_consent])}
        options={data.creative_preview} row={data.content} />}
      {publication && <SiteDistribution ctx={ctx} identity={data.content.id} />}
      <p className="whitespace-pre-wrap break-words text-sm text-muted-foreground">{String(data.content.body || '')}</p>
      <div className="grid gap-3 sm:grid-cols-2">{((data.content.asset_ids || []) as string[]).map(id => <AssetImage ctx={ctx} id={id} key={id} />)}</div>

      <WritingRecords ctx={ctx} data={data} />
      {data.content.cover_error ? <p role="status">待补封面 · {String(data.content.cover_error)}</p> : null}
      <details onToggle={event => setVisualOpen(event.currentTarget.open)}><summary className="cursor-pointer">杂志组图 · AI 主视觉与信息图</summary>
        {visualOpen && <ImageStudio apply={async job => {
          const result = await ctx.rest<{ id: string }>(`/visual-sets/${encodeURIComponent(job)}/apply`, { method: 'POST', body: versionRequest(data.content, {}) })
          setNewVersion(result.id); await changed()
        }} ctx={ctx} identity={data.content.id} kind="content" prepare={async () => ({ content_revision: data.content.content_revision })} />}
        {newVersion && <Button onClick={() => host.navigate(`/content?tab=drafts&record=${newVersion}`)} variant="link">查看新待审版本</Button>}
      </details>
      <ContentReview ctx={ctx} refresh={changed} row={data.content} showApprove={showApprove} />
      {data.action && <ActionManager ctx={ctx} listOwnsRetry={publication} onError={setError} publicationQueueLabel={publicationQueueLabel} refresh={changed} rows={[data.action]} />}
      {publication && data.measurement_key && data.content.publication_action_id === identity &&
        <PublicationMeasurements binding={data.measurement_key} ctx={ctx} identity={identity} key={data.measurement_key} />}
      {!embedded && data.content.id && <Button onClick={() => openWriter(data.content.id)} variant="outline">编辑内容</Button>}
      <Citations data={data} />
    </>}
  </div>
}

function WritingRecords({ ctx, data }: { ctx: PluginContext; data: Detail }) {
  const { content, training_application: report } = data

  return <>
    <CreativeRecord ctx={ctx} excluded={report?.excluded} previous={content.creative_previous}
      quality={content.quality} release={content.release} topic={content.selected_topic}
      unavailable={content.creative_unavailable} />
    {report && <TrainingRecord report={report} />}
    <ArticleLearning ctx={ctx} row={content} />
  </>
}

function ArticleLearning({ ctx, row }: { ctx: PluginContext; row: RecordRow }) {
  const skill = row.writing_skill as { platform?: string; rating_lesson?: string; rating_count?: number } | undefined

  if (!row.id || !row.content_revision || row.debug_id) {
    return null
  }

  return (
    <div className="space-y-3">
      <Button onClick={() => host.navigate(scopedWritingLink('/content?' + new URLSearchParams({
        tab: 'training', record: row.id, trainingPlatform: skill?.platform || 'xiaohongshu'
      })))} size="sm" variant="outline">加入写作训练</Button>
      {skill?.rating_lesson ? (
        <div className="space-y-1 text-sm">
          <h4 className="font-medium">AI 写作总结 · 参考了 {skill.rating_count} 篇的评分</h4>
          <p className="break-words text-muted-foreground">{skill.rating_lesson}</p>
        </div>
      ) : skill?.rating_count ? (
        <p className="text-xs text-muted-foreground">
          写稿时提供了 {skill.rating_count} 篇的评分，本次没有可展示的 AI 总结。
        </p>
      ) : null}
      <WritingFeedback
        article={row.id}
        ctx={ctx}
        generated={Boolean(skill || row.production_input)}
        key={JSON.stringify([row.id, row.content_revision, skill?.platform])}
        platform={skill?.platform}
        revision={String(row.content_revision)}
      />
    </div>
  )
}

function ArticleByline({ row }: { row: RecordRow }) {
  const skill = row.writing_skill as { revision: number; scene?: string; inherited?: boolean } | undefined
  const version = skill?.inherited ? '沿用账号默认' : skill?.revision ? '创作偏好 V' + skill.revision : '初始偏好'

  return <p className="text-sm">
    目标账号：{String(row.target_account || '请先确认发布账号')} · <ManuscriptTime row={row} />
    {skill && <span className="text-muted-foreground"> · {version}{skill.scene && ' · ' + skill.scene}</span>}
  </p>
}

function ManuscriptTime({ row }: { row: RecordRow }) {
  const created = row.created

  if (typeof created === 'string' && /[T ]\d{2}:\d{2}/.test(created) && Number.isFinite(Date.parse(created))) {
    return <>稿件时间：<time dateTime={created}>{formatTimestampMinute(created)}</time></>
  }

  return <>依据日期：{String(row.day || '未记录')}</>
}

function Citations({ data }: { data: Detail }) {
  const cited = data.sources.filter(source => (data.content.source_ids as string[] || []).includes(source.id))

  if (!cited.length) { return null }

  return <details><summary className="cursor-pointer">引用来源</summary>
    {cited.map(row => <p className="break-all text-sm" key={row.id}>{String(row.title || row.id)}{row.url ? ' · ' + row.url : ''}</p>)}
  </details>
}
