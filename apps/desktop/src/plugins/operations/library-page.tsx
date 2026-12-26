import { Button, CopyButton, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { type ReactNode, useCallback, useEffect, useState } from 'react'

import { AssetImage } from './asset-image'
import { ContentReview, GenerateContent } from './content-review'
import { EvidenceStorage } from './evidence-storage'
import { LayoutNotice, type LayoutReview, ReviewLink } from './layout-review'
import { ActionManager, ContentEditor } from './management'
import { PausedRuns } from './paused-runs'
import { ReportCard } from './report-card'
import type { RecordRow, StageRun } from './types'
import { Assets, NewRecord, Records } from './workbench-widgets'
import { InboxTransfer } from './workspace-inbox'
import type { OperationScope } from './workspace-state'

export interface Library {
  receipt_scope?: OperationScope
  layout_review?: LayoutReview | null
  task?: RecordRow[]
  asset?: RecordRow[]
  content?: RecordRow[]
  source?: RecordRow[]
  inbox?: RecordRow[]
  block?: RecordRow[]
  report?: RecordRow[]
  runs?: StageRun[]
  actions: RecordRow[]
  next?: string
}

interface LibraryPageProps {
  ctx: PluginContext
  section: string
  filter?: string
  readOnly?: boolean
  children?: (data: Library) => ReactNode
  record?: string
}

export function LibraryPage(props: LibraryPageProps) {
  const [assetFilter, setAssetFilter] = useState('')

  if (props.section !== 'assets') {
    return <LibraryResults {...props} />
  }

  return (
    <>
      <div aria-label="图片素材筛选" className="flex gap-2 px-4 pt-4" role="group">
        {[['', '普通图片'], ['covers', '生成的封面图']].map(([value, label]) => (
          <Button aria-pressed={assetFilter === value} key={value} onClick={() => setAssetFilter(value)}
            size="sm" variant={assetFilter === value ? 'secondary' : 'ghost'}>
            {label}
          </Button>
        ))}
      </div>
      <LibraryResults {...props} filter={assetFilter} key={assetFilter} />
    </>
  )
}

function LibraryResults({ ctx, section, filter = '', record = '', readOnly, children }: LibraryPageProps) {
  const [data, setData] = useState<Library | null>(null)
  const [error, setError] = useState('')
  const [cursor, setCursor] = useState('')

  const refresh = useCallback(async () => {
    const value = await ctx.rest<Library>(
      `/library/${section}?before=${cursor || 0}&filter=${filter}&record=${encodeURIComponent(record)}`
    )

    setData(value)
  }, [ctx, section, cursor, filter, record])

  useEffect(() => {
    let disposed = false
    let busy = false

    const load = async () => {
      if (busy) {
        return
      }

      busy = true

      try {
        const value = await ctx.rest<Library>(
          `/library/${section}?before=${cursor || 0}&filter=${filter}&record=${encodeURIComponent(record)}`
        )

        if (!disposed) {
          setData(value)
          setError('')
        }
      } catch (reason) {
        if (!disposed) {
          setError(String(reason))
        }
      } finally {
        busy = false
      }
    }

    void load()

    const update=()=>{if(!document.hidden){void load()}}
    const timer = setInterval(update, 5000)
    document.addEventListener('visibilitychange',update)

    return () => {
      disposed = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange',update)
    }
  }, [ctx, section, cursor, filter, record])
  const props = { ctx, readOnly, refresh, onError: setError }

  return (
    <div className="space-y-4 p-4 text-sm">
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">正在加载…</p>}
      {data && (
        <>
          {section === 'interactions' && filter === 'comment' && (
            <>
              <LayoutNotice kind="comment" opened={data.actions.find(row => row.id === record)?.id} review={data.layout_review} />
              {record && <ReviewLink kind="comment" />}
            </>
          )}
          {children ? children(data) : <LibraryContents {...props} data={data} filter={filter} section={section} />}
          {data.next && (
            <Button onClick={() => setCursor(data.next!)} variant="outline">
              更早记录
            </Button>
          )}
          {cursor && (
            <Button onClick={() => setCursor('')} variant="ghost">
              返回最新
            </Button>
          )}
        </>
      )}
    </div>
  )
}

interface ContentProps {
  readOnly?: boolean
  ctx: PluginContext
  data: Library
  section: string
  filter: string
  refresh: () => Promise<unknown>
  onError: (error: string) => void
}

function LibraryContents({ data, section, filter, ...props }: ContentProps) {
  const { ctx } = props
  const content = (data.content || []).filter(row => matchesContent(row, filter))

  const actions = data.actions

  return (
    <>
      {section === 'assets' && (
        <>
          <Assets {...props} content={[]} coversOnly={filter === 'covers'} rows={data.asset || []} />
          <EvidenceStorage ctx={ctx} />
        </>
      )}
      {section === 'content' && filter !== 'published' && (
        <>
          <GenerateContent ctx={ctx} refresh={props.refresh} />
          <div className="grid gap-4 sm:grid-cols-2">
            {content.map(row => (
              <ContentCard ctx={ctx} key={row.id} refresh={props.refresh} row={row} />
            ))}
          </div>
          <details>
            <summary className="cursor-pointer">编辑内容版本</summary>
            <ContentEditor {...props} assets={data.asset || []} rows={content} sources={data.source || []} />
          </details>
        </>
      )}
      {section === 'content' &&
        filter === 'published' &&
        actions.map(row => <PublicationCard {...props} key={row.id} row={row} />)}
      {section === 'interactions' && (
        <>
          <ActionManager {...props} listOwnsRetry={!!data.layout_review} rows={actions} />
          <details>
            <summary className="cursor-pointer">待处理与上下文</summary>
            <InboxTransfers data={data} filter={filter} {...props} />
            <Records
              rows={[...(data.inbox || []).filter(row => !filter || row.kind === filter), ...(data.block || [])]}
            />
          </details>
        </>
      )}
      {section === 'history' && <HistoryContents {...props} data={data} />}
      {section === 'reports' && (data.report || []).map(row => <ReportCard ctx={ctx} key={row.id} row={row} />)}
      {!actions.length && ['interactions', 'content'].includes(section) && (
        <p className="text-muted-foreground">暂无外部执行记录；未提交的内容不会标记为已发布。</p>
      )}
    </>
  )
}

function HistoryContents({ ctx, data, readOnly, onError, refresh }: Omit<ContentProps, 'section' | 'filter'>) {
  return <>
    {!readOnly && <>
      <PausedRuns ctx={ctx} />
      <NewRecord ctx={ctx} kind="task" onError={onError} onSaved={refresh} />
    </>}
    <Records rows={data.task || []} />
    <CopyButton label="复制执行记录" text={JSON.stringify(data.runs, null, 2)} />
    <Records rows={data.runs || []} runs />
  </>
}

function matchesContent(row: RecordRow, filter: string) {
  const scheduled = (row.release as { state?: string } | undefined)?.state === 'scheduled'
  const active = ['published', 'confirmed', 'submitted', 'unknown', 'executing', 'queued'].includes(String(row.publication_state))

  return !active && (filter === 'pending' ? scheduled : !scheduled)
}

function InboxTransfers({ data, filter, ctx, refresh, onError }: Omit<ContentProps, 'section'>) {
  return (data.inbox || []).filter(row => (!filter || row.kind === filter) && row.state === 'needs_review').map(row =>
    <div className="space-y-1 py-2" key={row.id}>
      <p>{String(row.text || row.id)}</p>
      <Button onClick={() => void ctx.rest('/attention/inbox/handled', {
        method: 'POST', body: { id: row.id }
      }).then(refresh).catch(e => onError(String(e)))} size="sm" variant="outline">标记已处理</Button>
      <InboxTransfer ctx={ctx} failed={onError} row={row} saved={refresh} />
    </div>)

}

function ContentCard({ ctx, row, refresh }: { ctx: PluginContext; row: RecordRow; refresh: () => Promise<unknown> }) {
  const ids = (row.asset_ids || []) as string[]

  return (
    <article className="min-w-0 space-y-2 rounded-lg bg-muted/30 p-3">
      {ids.map(id => <AssetImage ctx={ctx} id={id} key={id} />)}
      <h3 className="font-medium">{String(row.title)}</h3>
      <p className="text-xs text-muted-foreground">
        {row.publication_state
          ? (
              {
                published: '已发布',
                confirmed: '已核对成功',
                submitted: '已提交待核对',
                unknown: '结果待核对',
                failed: '发布失败',
                cancelled: '已取消'
              } as Record<string, string>
            )[String(row.publication_state)] || '正在处理'
          : (row.release as { state?: string } | undefined)?.state === 'scheduled' ? '已排期' : '待审核'}{' '}
        · {formatTimestamp(String(row.created))}
      </p>
      <p className="whitespace-pre-wrap break-words">{String(row.body)}</p>
      {typeof row.parent_content_id === 'string' && <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        <span>自动修订版本 · 第 {String(row.revision_index)} 轮；原稿已保留</span>
        <Button onClick={() => host.navigate(`/content?tab=drafts&record=${encodeURIComponent(String(row.parent_content_id))}`)} variant="link">查看上一版本</Button>
      </div>}
      {(row.quality as { pass?: boolean; reason?: string } | undefined)?.pass === false && <p className="text-sm text-muted-foreground">
        自动检查提示：{String((row.quality as { reason?: string }).reason || '请核对图文内容')}
      </p>}
      <ContentReview ctx={ctx} refresh={refresh} row={row} />
      <details>
        <summary className="cursor-pointer">查看正文与来源</summary>
        <Records rows={[row]} />
      </details>
      {!ids.length && (
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => host.navigate('/materials?tab=assets')} variant="link">
            添加授权图片
          </Button>
          <CopyButton
            label="复制纯文字内容"
            text={`${String(row.title)}\n\n${String(row.body)}`}
          >
            复制纯文字内容（可粘贴到文字渠道）
          </CopyButton>
        </div>
      )}
    </article>
  )
}

function PublicationCard({ row, ...props }: Omit<ContentProps, 'data' | 'section' | 'filter'> & { row: RecordRow }) {
  const payload = typeof row.data === 'string' ? JSON.parse(row.data) : row.data
  const content = payload?.content

  return (
    <article className="space-y-3">
      {content && (
        <ContentCard
          ctx={props.ctx}
          refresh={props.refresh}
          row={{ ...content, id: String(content.id || row.id), created: row.created, publication_state: row.state }}
        />
      )}
      <ActionManager {...props} rows={[row]} />
    </article>
  )
}
