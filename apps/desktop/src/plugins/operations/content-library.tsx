import { Button, Codicon, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react'

import { AssetImage } from './asset-image'
import { QuickCover } from './quick-cover'
import { ContentPreview } from './content-preview'
import { ApproveContent, GenerateContent } from './content-review'
import { GenerateCoversButton } from './generate-covers-button'
import { type PublicationWait, PublicationWaiting } from './publication-waiting'
import type { RecordRow } from './types'
import { openWriter } from './writing/navigation'

interface Summary extends RecordRow {
  title?: string
  excerpt?: string
  created: string
  asset_ids: string[]
  publication_state?: string
  quality_pass?: boolean | number
  cover_error?: string
  quality_reason?: string
  automatic_review?: { approved: boolean; reason: string; scores: { text: number | null; visual: number | null } }
  release?: { reviewer?: string; state: string; publish_at?: string; account_id?: string; detail?: string; waiting?: PublicationWait }
}
interface Catalog {
  compact: boolean
  content?: Summary[]
  actions: Summary[]
  next?: string
  has_active: boolean
  counts: { needs_work?: number; drafts: number; pending: number; published: number }
}

const states: Record<string, string> = { queued: '等待发布', executing: '正在发布', submitted: '已提交待核对', unknown: '结果待核对',
  published: '已发布', confirmed: '已核对成功', failed: '发布失败', cancelled: '已取消', blocked: '需要处理', confirmed_not_published: '已确认未发布' }

const filters = [['all', '全部'], ['in_progress', '进行中'], ['unverified', '待核验'], ['needs_attention', '待核对 / 待处理'], ['published', '已发布'], ['failed', '失败 / 取消']]
const emptyMessages: Record<string, string> = { needs_work: '当前没有待完善的稿件。', pending: '暂无已排期稿件，审核通过后会显示在这里。', published: '当前筛选下暂无发布记录。', drafts: '暂无待审核稿件，可以生成图文或选择其他分类。' }

function label(row: Summary) {
  const status = row.publication as { platform?: string } | null

  if (['submitted', 'unknown'].includes(row.publication_state || '') && status?.platform === 'published') {
    return row.verification_stale ? '此前确认发布 · 待复核' : '平台已发布 · 内容待核对'
  }

  if (row.publication_state) { return states[row.publication_state] || row.publication_state }

  if (row.release?.state === 'scheduled') { return row.release.waiting ? '等待网页执行器' : '已排期' }

  if (['paused', 'needs_attention'].includes(row.release?.state || '')) { return '排期待处理' }

  return '待审核'
}

function ContentToolbar({ counts, restricted, refresh, showAll, children }: { children?: ReactNode; counts?: Catalog['counts']; restricted: boolean; refresh: () => Promise<unknown>; showAll: () => void }) {
  return <div className="flex flex-wrap items-center gap-3 text-sm">
    {counts && <p className="mr-auto text-muted-foreground">{counts.needs_work !== undefined && `待完善 ${counts.needs_work} · `}待审核 {counts.drafts} · 已排期 {counts.pending} · 发布记录 {counts.published}</p>}
    {restricted && <Button onClick={showAll} variant="outline">查看全部记录</Button>}
    {children}
    <Button onClick={() => void refresh()} variant="outline">刷新内容</Button>
  </div>
}

function emptyMessage(tab: string, record: string) {
  return record ? '未找到指定记录，可返回全部内容。' : emptyMessages[tab]
}

function initialPublicationStatus(value?: string | null) {
  return filters.find(([id]) => id === value)?.[0] ?? 'all'
}

export function ContentLibrary({ ctx, tab, record = '', initialStatus = 'all', initialCursor = '', focusId = '', onStatusChange }: { initialCursor?: string | null; focusId?: string | null; onStatusChange?: (value:string)=>void; initialStatus?: string | null; ctx: PluginContext; tab: string; record?: string }) {
  const [data, setData] = useState<Catalog | null>(null)
  const [error, setError] = useState('')
  const [cursor, setCursor] = useState(initialCursor || '')
  const [status, setStatus] = useState(() => initialPublicationStatus(initialStatus))
  const [recordFilter, setRecordFilter] = useState(record)
  const [selected, setSelected] = useState<string | null>(record || null)
  const [cover, setCover] = useState<string | null>(null)
  const list = useRef<HTMLDivElement>(null)
  const restored = useRef(false)
  useEffect(() => {
    if (!data || !focusId || restored.current) return
    const card = Array.from(list.current?.querySelectorAll<HTMLElement>('[data-content]') || []).find(node => node.dataset.content === focusId)
    if (card) { card.scrollIntoView?.({block:'center'}); restored.current = true }
  }, [data, focusId])
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(async () => { setRevision(value => value + 1) }, [])
  const polling = data?.has_active ? 5000 : tab === 'pending' ? 30000 : 0
  useEffect(() => {
    let disposed = false, busy = false

    const load = async () => {
      if (busy) { return }
      busy = true

      try {
        const query = new URLSearchParams({ filter: tab, before: cursor || '0', record: recordFilter, status, compact: 'true' })
        const value = await ctx.rest<Catalog>(`/library/content?${query}`)

        if (!value.compact) { throw new Error('请重启后台以加载新的内容管理接口') }

        if (!disposed) { setData(value); setError('') }
      } catch (reason) { if (!disposed) { setError(String(reason)) } }
      finally { busy = false }
    }

    const visible = () => { if (!document.hidden) { void load() } }
    void load()
    const timer = polling ? setInterval(visible, polling) : undefined
    document.addEventListener('visibilitychange', visible)
    window.addEventListener('focus', visible)

    return () => { disposed = true; clearInterval(timer); document.removeEventListener('visibilitychange', visible); window.removeEventListener('focus', visible) }
  }, [ctx, tab, cursor, recordFilter, status, revision, polling])
  const rows = tab === 'published' ? data?.actions || [] : data?.content || []

  const showAll = () => { setRecordFilter(''); setCursor(''); setSelected(null); setData(null); setRevision(value => value + 1) }

  return <div ref={list} className="space-y-4 p-4">
    <ContentToolbar counts={data?.counts} refresh={refresh} restricted={Boolean(recordFilter)} showAll={() => onStatusChange ? onStatusChange(status) : showAll()}>
      {tab === 'drafts' && <GenerateCoversButton ctx={ctx} record={recordFilter} refresh={refresh} />}
    </ContentToolbar>
    {tab === 'drafts' && <div className="flex flex-wrap items-start gap-2"><Button onClick={() => openWriter('', {cursor})}>手动写稿</Button><GenerateContent ctx={ctx} refresh={refresh} /></div>}
    {tab === 'published' && <div aria-label="发布状态筛选" className="flex flex-wrap gap-2">{filters.map(([value, title]) => <Button aria-pressed={status === value} key={value} onClick={() => {
      if (onStatusChange) onStatusChange(value)
      else {setStatus(value); showAll()}
    }} size="sm" variant={status === value ? 'secondary' : 'ghost'}>{title}</Button>)}</div>}
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">正在加载内容…</p>}
    {data && !rows.length && <p className="rounded border border-dashed p-8 text-center text-muted-foreground">{emptyMessage(tab, recordFilter)}</p>}
    {rows.map(row => <ContentCard key={row.id} ctx={ctx} row={row} tab={tab} expanded={selected === row.id}
      toggle={() => setSelected(selected === row.id ? null : row.id)} refresh={refresh}
      onEdit={() => openWriter(row.id, {cursor})} onCover={() => setCover(row.id)} />)}
    {cover && <QuickCover ctx={ctx} id={cover} close={() => setCover(null)} saved={refresh}
      design={() => openWriter(cover, {cover:true, cursor})} />}
    <div className="flex gap-2">
      {data?.next && <Button onClick={() => { setCursor(data.next!); setSelected(null); setData(null) }} variant="outline">更早记录</Button>}
      {cursor && <Button onClick={() => { setCursor(''); setSelected(null); setData(null) }} variant="ghost">返回最新</Button>}
    </div>
  </div>
}


function ContentCard({ctx, row, tab, expanded, toggle, refresh, onEdit, onCover}: {
  ctx: PluginContext; row: Summary; tab: string; expanded: boolean; toggle: () => void
  refresh: () => Promise<unknown>; onEdit: () => void; onCover: () => void
}) {
  const editable = tab !== 'published' && !row.publication_state
  const approve = editable && !['scheduled', 'waiting_slot'].includes(row.release?.state || '')
  return <article className="overflow-hidden rounded-xl border" data-content={row.id}>
    <CardSummary expanded={expanded} ctx={ctx} editable={editable} onEdit={onEdit} onCover={onCover} row={row}>
      <Button aria-expanded={expanded} onClick={toggle} size="sm" variant="link">
        {expanded ? '收起详情' : '展开全文和图片'}
      </Button>
      {expanded && <ContentPreview ctx={ctx} embedded={tab !== 'published'} identity={row.id} publication={tab === 'published'}
        refresh={refresh} showApprove={!approve}
        snapshotKey={JSON.stringify([row.content_revision, row.publication_state, row.publication, row.checked_at, row.release])} />}
    </CardSummary>
    <div className="flex justify-end px-4 pb-3">
      {approve ? <ApproveContent ctx={ctx} row={row} refresh={refresh} /> :
        <Button size="sm" variant="ghost" aria-expanded={expanded} onClick={toggle}>
          {expanded ? '收起详情' : editable ? '查看或调整排期' : '查看发布结果'}
        </Button>}
    </div>
  </article>
}

function CardSummary({ ctx, row, editable, onCover, onEdit, children, expanded }: {
  expanded: boolean; children: ReactNode; ctx: PluginContext; row: Summary; editable: boolean; onEdit: () => void; onCover: () => void
}) {
  const status = label(row)
  return <div className="flex gap-4 p-4">
        <CardCover ctx={ctx} asset={row.asset_ids?.[0]} editable={editable} onCover={onCover} />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex items-start gap-3">
            <h2 className="min-w-0 flex-1 break-words font-semibold">{row.title || '未命名图文'}</h2>
            {(!editable || status !== '待审核') && <span className="shrink-0 rounded bg-muted px-2 py-1 text-xs">{status}</span>}
            {editable && <Button onClick={onEdit} size="sm" variant="outline">编辑文章</Button>}
          </div>
          {!expanded && <p className="line-clamp-3 whitespace-pre-wrap text-sm text-muted-foreground">{row.excerpt}</p>}
          {children}
          <p className="text-xs text-muted-foreground">{formatTimestamp(row.created)}{row.release?.publish_at && ` · 发布时间：${formatTimestamp(row.release.publish_at)}`}</p>
          {(row.quality_pass === false || row.quality_pass === 0) && <p className="text-sm">自动检查待完善：{row.quality_reason}</p>}
          {row.cover_error && <p className="text-sm">待补封面 · {row.cover_error}</p>}
          <CardMetadata row={row} />
          <PublicationWaiting waiting={row.release?.waiting} />
          {row.release?.detail && <p className="text-sm">{row.release.detail}</p>}
        </div>
      </div>
}


function CardCover({ctx, asset, editable, onCover}: {
  ctx: PluginContext; asset?: string; editable: boolean; onCover: () => void
}) {
  if (!asset && !editable) return null
  return <div className="w-20 shrink-0 space-y-1 self-start sm:w-24">
    <div className="aspect-[3/4] overflow-hidden rounded-lg bg-muted">
      {asset && <AssetImage ctx={ctx} id={asset} className="size-full object-cover" />}
    </div>
    {editable && <Button className="w-full" onClick={onCover} size="sm" variant="outline">
      <span aria-hidden="true"><Codicon name="file-media" /></span>换封面
    </Button>}
  </div>
}


function CardMetadata({ row }: { row: Summary }) {
  if (!row.parent_content_id && !row.release?.account_id && !row.automatic_review) return null
  return <details className="space-y-1 text-xs text-muted-foreground">
    <summary className="cursor-pointer">稿件信息</summary>
          {Boolean(row.parent_content_id) && <p className="text-xs text-muted-foreground">{row.manual_revision ? '人工编辑版本' : '自动修订版本'} · 原稿已保留</p>}
          {row.release?.account_id && <p className="text-xs">发布账号：{row.release.account_id}</p>}
          {row.automatic_review && <p className="text-sm">{row.release?.state === 'scheduled' ? (row.release.reviewer === 'automatic' ? '自动审核排期' : '人工审核排期') : row.automatic_review.reason} · 正文 {row.automatic_review.scores.text ?? '未评分'} · 图片 {row.automatic_review.scores.visual ?? '未评分'}</p>}
  </details>
}
