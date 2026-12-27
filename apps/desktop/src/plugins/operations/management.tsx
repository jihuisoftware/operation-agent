import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { ActionEvidence, PublicationStatus } from './action-evidence'
import { ActionInspector } from './action-inspector'
import { revisionBody } from './action-revision'
import type { RecordRow } from './types'
import { openWriter } from './writing/navigation'

interface ManagementProps {
  listOwnsRetry?: boolean
  publicationQueueLabel?: string
  ctx: PluginContext
  refresh: () => Promise<unknown>
  onError: (error: string) => void
}

const states: Record<string, string> = {
  queued: '等待执行',
  executing: '执行中',
  published: '已发布',
  confirmed: '已核对成功',
  submitted: '已提交，待核对',
  unknown: '结果不明',
  blocked: '已阻止',
  failed: '失败',
  cancelled: '已取消',
  confirmed_not_published: '人工确认未成功'
}

const kinds: Record<string, string> = { publish: '图文发布', comment: '主动评论', reply: '评论回复', dm: '私信处理', follow: '回关' }

const publicationResolutions = { published: '确认发布成功', confirmed_not_published: '确认发布失败' }
const interactionResolutions = { confirmed_not_published: '确认未执行成功', confirmed: '确认已成功', failed: '确认失败，暂不重试' }

export function ActionManager({ rows, ...props }: ManagementProps & { rows: RecordRow[] }) {
  return (
    <div className="grid gap-3">
      {rows.map(row => (
        <ActionCard {...props} key={JSON.stringify([row.id, row.action_revision])} row={row} />
      ))}
    </div>
  )
}

function actionStateLabel(row: RecordRow) {
  if (row.kind === 'publish' && row.check_failed) {return '未发布：未找到目标笔记'}

  if (row.kind === 'publish' && row.state === 'confirmed_not_published') {return '人工确认发布失败'}

  return states[String(row.state)] || String(row.state)
}

function ActionCard({ ctx, row, refresh, onError, listOwnsRetry, publicationQueueLabel }: ManagementProps & { row: RecordRow }) {
  const [evidence, setEvidence] = useState('')
  const [resolution, setResolution] = useState('confirmed_not_published')
  const [pending, setPending] = useState(false)
  const state = String(row.state)
  const isPublication = row.kind === 'publish'
  const resolutions: Record<string, string> = isPublication ? publicationResolutions : interactionResolutions
  const note = evidence.trim() || (isPublication ? '人工核对：' + resolutions[resolution] : '')

  const execute = async (operation: string) => {
    setPending(true)

    try {
      const guard = revisionBody(row.action_revision)
      await ctx.rest(`/actions/${encodeURIComponent(row.id)}/${operation}`, {
        method: 'POST', body: { state: resolution, evidence: operation === 'resolve' ? note : evidence, ...guard }
      })
      await refresh()
    } catch (error) {
      if (operation === 'retry') {await refresh()}
      onError(String(error))
    } finally {
      setPending(false)
    }
  }

  return (
    <article className="grid gap-2 rounded border p-3">
      <strong>
        {kinds[String(row.kind)] || String(row.kind)} · {publicationQueueLabel || actionStateLabel(row)}
      </strong>
      <p className="break-all text-xs">
        动作 {row.id} · 规则 v{String(row.version)} · {String(row.day)}
      </p>
      {isPublication && !publicationQueueLabel && <PublicationStatus result={typeof row.result === 'string' ? JSON.parse(row.result) : row.result} state={state} />}
      <details><summary className="cursor-pointer">原始执行回执</summary><pre className="whitespace-pre-wrap text-xs">{typeof row.result === 'string' ? row.result : JSON.stringify(row.result, null, 2)}</pre></details>
      <ActionInspector ctx={ctx} listOwnsRetry={listOwnsRetry} publicationQueueLabel={publicationQueueLabel} refresh={refresh} row={row} />
      <ActionEvidence ctx={ctx} row={row} />
      {!publicationQueueLabel && (['unknown', 'blocked', 'submitted', 'failed'].includes(state) || (row.kind === 'publish' && ['cancelled', 'confirmed_not_published'].includes(state))) && (
        <>
          <details><summary className="cursor-pointer">补充人工核对记录</summary>
          <select
            aria-label="人工核对结果"
            className="border bg-background"
            onChange={e => setResolution(e.target.value)}
            value={resolution}
          >
            {Object.entries(resolutions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <input
            aria-label="核对证据"
            className="border bg-transparent p-2"
            onChange={e => setEvidence(e.target.value)}
            placeholder={isPublication ? '结果链接或核对说明（选填）' : '结果链接或核对说明'}
            value={evidence}
          />
          <Button disabled={pending || !note} onClick={() => void execute('resolve')} size="sm" type="button">
            保存人工核对
          </Button>
          </details>
        </>
      )}
      {!isPublication && !listOwnsRetry && state === 'confirmed_not_published' && (
        <button disabled={pending} onClick={() => void execute('retry')}>
          按当前规则重新执行
        </button>
      )}
      {state === 'queued' && (
        <button disabled={pending} onClick={() => void execute('cancel')}>
          取消待执行动作
        </button>
      )}
    </article>
  )
}

export function ContentEditor({ rows }: ManagementProps & { rows: RecordRow[]; assets: RecordRow[]; sources: RecordRow[] }) {
  const [selected, setSelected] = useState(rows.length === 1 ? rows[0].id : '')

  return <section className="flex flex-wrap gap-2">
    <select aria-label="加载内容版本" className="border bg-background p-2" onChange={event => setSelected(event.target.value)} value={selected}>
      <option value="">全新手稿</option>{rows.map(row => <option key={row.id} value={row.id}>{String(row.title || row.id)}</option>)}
    </select>
    <Button onClick={() => openWriter(selected)}>打开独立写稿页</Button>
    <p className="text-sm text-muted-foreground">编辑现有稿件后提交审核，会更新原内容并取消旧排期；请重新审核后安排发布。</p>
  </section>
}
