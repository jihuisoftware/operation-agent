import { Button,Codicon,formatTimestamp, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react'

import { publicationStepName } from './action-evidence'
import { confirmUnpublished, revisionBody } from './action-revision'
import { AssetImage } from './asset-image'
import { PUBLICATION_RETRY_MS } from './browser-timeouts'
import { ContentPreview } from './content-preview'
import { ApproveContent, GenerateContent } from './content-review'
import { DeclinedWorks } from './creative-decision'
import { GenerateCoversButton } from './generate-covers-button'
import { LayoutNotice, type LayoutReview } from './layout-review'
import { PublicationConflict, type VerificationHold } from './publication-conflict'
import { type PublicationWait, PublicationWaiting } from './publication-waiting'
import { QuickCover } from './quick-cover'
import {useWorkRemoval} from "./recycle-controls"
import { type ReviewCounts, ReviewDetail, ReviewFilter, type ReviewOutcome, ReviewProgress, VerificationProgress } from './review-progress'
import { PublishNow } from './schedule-actions'
import { Problem } from './simple-problem'
import { SiteDistribution } from './site-distribution'
import type { RecordRow } from './types'
import {$workspaces,ownerKey} from "./workspace-state"
import { openWriter } from './writing/navigation'

export interface Summary extends RecordRow {
  title?: string
  work_name?: string
  excerpt?: string
  created: string
  asset_ids: string[]
  can_retry?: boolean
  publish_pause?: string | null
  platform_published?: number
  queue_phase?: string
  queue_position?: number
  publish_step?: {name: string; phase: string; at: string}
  retry_error?: string
  publication_state?: string
  quality_pass?: boolean | number
  material_problem?:string
  cover_error?: string
  quality_reason?: string
  review_outcome?: ReviewOutcome
  tracking?: { state?: string; next_check_at?: string; attempts?: number }
  release?: { reviewer?: string; state: string; publish_at?: string; account_id?: string; detail?: string; waiting?: PublicationWait }
}
interface Catalog {
  declined_count?: number
  layout_review?: LayoutReview | null
  review_counts?: ReviewCounts
  compact: boolean
  content?: Summary[]
  actions: Summary[]
  next?: string
  queue_count?: number
  has_active: boolean
  counts: { needs_work?: number; drafts: number; pending: number; published: number }
}

const states: Record<string, string> = { queued: '等待发布', executing: '正在发布', submitted: '已提交待核对', unknown: '结果待核对',
  published: '已发布', confirmed: '已核对成功', failed: '发布失败', cancelled: '已取消', blocked: '发布受阻', confirmed_not_published: '人工确认发布失败' }

const filters = [['all', '全部'], ['in_progress', '进行中'], ['unverified', '待核验'], ['published', '已发布'], ['failed', '失败 / 取消']]
const emptyMessages: Record<string, string> = { needs_work: '当前没有待完善的稿件。', pending: '暂无已排期稿件，审核通过后会显示在这里。', published: '当前筛选下暂无发布记录。', drafts: '暂无待审核稿件，可以生成图文或选择其他分类。' }

const queuedStages: Record<string, string> = { account_queued: '检查账号', publish_queued: '发布', verify_queued: '核对发布结果' }

function queueLabel(row: Summary) {
  const phase = row.queue_phase

  if (!phase) {return ''}

  if (queuedStages[phase]) {
    const position = row.queue_position === 1 ? '正在排队（队首）' : `排队中（第 ${row.queue_position} 位）`

    return `${position} · 等待${queuedStages[phase]}`
  }

  if (phase === 'account_running') {return '正在检查发布账号'}

  if (phase === 'verify_running') {return '正在核对发布结果'}

  if (phase === 'publish_running') {
    const step = row.publish_step

    if (!step) {return '已领取 · 等待网页响应'}
    const prefix = {completed: '已完成', failed: '步骤失败', started: '正在执行'}[step.phase] || '网页步骤'

    return prefix + ' · ' + publicationStepName(step.name)
  }

  return '等待执行器更新状态'
}

export function contentStatus(row: Summary) {
  if (row.check_failed) {return '未发布：未找到目标笔记'}
  const status = row.publication as { platform?: string } | null

  if (['submitted', 'unknown'].includes(row.publication_state || '') && status?.platform === 'published' && row.platform_published !== 0) {
    return row.verification_stale ? '此前确认发布 · 待复核' : '平台已发布 · 内容待核对'
  }

  if (row.publication_state) { return states[row.publication_state] || row.publication_state }

  if (row.material_problem) {return '待补资料'}

  if (row.release?.state === 'scheduled') { return row.release.waiting ? '等待网页执行器' : '已排期' }

  if (row.release?.state === 'paused') {return '排期暂停'}

  if (row.release?.state === 'needs_attention') {return '排期待处理'}

  if (row.release?.state === 'awaiting_verification') {
    const prior = (row.release as VerificationHold).conflict

    if (prior.state === 'cleared') { return '已审核 · 可重新排期' }

    return ['published', 'confirmed'].includes(prior.state) ? '已审核 · 同文已发布' : '已审核 · 待核对'
  }

  if (row.release?.state === 'waiting_slot') {return '等待排期'}

  if (row.cover_error) {return '待补封面'}

  if (row.quality_pass === false || row.quality_pass === 0) {return '待完善'}

  return '待审核'
}

function ContentToolbar({ counts, tab, restricted, refresh, showAll, children }: { tab:string; children?: ReactNode; counts?: Catalog['counts']; restricted: boolean; refresh?: () => Promise<unknown>; showAll: () => void }) {
  const captions: Record<string,string> = {drafts:'待审核',needs_work:'待完善',pending:'发布排期',published:'发布记录'}
  const count = counts?.[tab as keyof Catalog['counts']]

  return <div className="flex flex-wrap items-center gap-2 text-sm">
    {count !== undefined && <p className="mr-auto font-medium">{captions[tab]} · {count}</p>}
    {restricted && <Button onClick={showAll} variant="outline">查看全部记录</Button>}
    {children}
    {refresh && <Button onClick={() => void refresh()} variant="outline">刷新内容</Button>}
  </div>
}

function draftFilter(tab:string,record:string,data:Catalog|null,status:string,change:(next:string)=>void) {
  if (tab !== 'drafts' || record || !data?.review_counts) {return null}

  return <ReviewFilter change={change} counts={data.review_counts} value={status} />
}

function emptyMessage(tab: string, record: string, status:string) {
  if(tab==='drafts' && status!=='all'){return '没有符合审核条件的稿件'}

  return record ? '未找到指定记录，可返回全部内容。' : emptyMessages[tab]
}

function initialPublicationStatus(value?: string | null) {
  return filters.find(([id]) => id === value)?.[0] ?? 'all'
}

function filterTitle(value: string, title: string, data: Catalog | null) {
  return value === 'in_progress' && data?.queue_count ? `${title}（${data.queue_count}）` : title
}

interface DraftToolsProps {
  ctx: PluginContext
  cursor: string
  record: string
  refresh: () => Promise<unknown>
  declined?: number
}

function DraftTools({ ctx, cursor, record, refresh, declined }: DraftToolsProps) {
  return <>
    <Button onClick={() => openWriter('', { cursor })} variant="outline">手动写稿</Button>
    <GenerateContent ctx={ctx} refresh={refresh} />
    <GenerateCoversButton ctx={ctx} record={record} refresh={refresh} />
    {declined ? <DeclinedWorks count={declined} ctx={ctx} refresh={refresh} /> : null}
  </>
}

function refreshInterval(tab: string, active = false) {
  if (active || tab === 'published') {return 5000}

  return tab === 'pending' ? 30000 : 0
}

export function ContentLibrary({ ctx, tab, record = '', initialStatus = 'all', initialCursor = '', focusId = '', onStatusChange }: { initialCursor?: string | null; focusId?: string | null; onStatusChange?: (value:string)=>void; initialStatus?: string | null; ctx: PluginContext; tab: string; record?: string }) {
  const [data, setData] = useState<Catalog | null>(null)
  const [held, setHeld] = useState<{ row: Summary; release: VerificationHold }>()
  const [error, setError] = useState('')
  const [cursor, setCursor] = useState(initialCursor || '')
  const [status, setStatus] = useState(() => initialPublicationStatus(initialStatus))
  const [recordFilter, setRecordFilter] = useState(record)
  const [selected, setSelected] = useState<string | null>(record || null)
  const [cover, setCover] = useState<string | null>(null)
  const restored = useRef(false)

  const restoreCard = useCallback((card: HTMLElement | null) => {
    if (!card || restored.current) { return }
    card.scrollIntoView?.({ block: 'center' })
    restored.current = true
  }, [])

  const [revision, setRevision] = useState(0)
  const refresh = useCallback(async () => { setRevision(value => value + 1) }, [])
  const owner=useValue(host.state.requestOwner)
  const workspace=useValue($workspaces)[ownerKey(owner)]?.selected
  const removal=useWorkRemoval(ctx,workspace,refresh)
  const polling = refreshInterval(tab, data?.has_active)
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
  const opened = data?.actions?.find(row => row.id === selected)?.id
  const localRecord = data?.actions?.find(row => row.id === recordFilter)?.id

  const showAll = () => { setRecordFilter(''); setCursor(''); setSelected(null); setData(null); setRevision(value => value + 1) }

  return <div className="space-y-4 px-5 py-3">
    <LayoutNotice expand={setSelected} kind="publish" localRecord={localRecord} opened={opened} review={data?.layout_review} />
    <ContentToolbar counts={data?.counts} refresh={tab === 'pending' ? undefined : refresh} restricted={Boolean(recordFilter)} showAll={() => onStatusChange ? onStatusChange(status) : showAll()} tab={tab}>
      {draftFilter(tab,recordFilter,data,status,value=>{setStatus(value);showAll()})}
      {tab === 'drafts' && <DraftTools ctx={ctx} cursor={cursor} declined={data?.declined_count}
        key={JSON.stringify([ownerKey(owner), workspace?.business_id, workspace?.topic_id])} record={recordFilter} refresh={refresh} />}
    </ContentToolbar>

    {tab === 'published' && <div aria-label="发布状态筛选" className="flex flex-wrap gap-2">{filters.map(([value, title]) => <Button aria-pressed={status === value} key={value} onClick={() => {
      if (onStatusChange) {onStatusChange(value)}
      else {setStatus(value); showAll()}
    }} size="sm" variant={status === value ? 'secondary' : 'ghost'}>{filterTitle(value, title, data)}</Button>)}</div>}
    {held && !rows.some(row => row.id === held.row.id) &&
      <PublicationConflict ctx={ctx} hold={held.release} images={held.row.asset_ids.length} key={held.row.id} title={held.row.title || '未命名图文'} />}
    {removal.notice}
    {error && <Problem error={error}/>}
    {!data && !error && <p role="status">正在加载内容…</p>}
    {data && !rows.length && <p className="rounded border border-dashed p-8 text-center text-muted-foreground">{emptyMessage(tab, recordFilter,status)}</p>}
    {rows.map(row => <ContentCard ctx={ctx} expanded={selected === row.id} key={row.id} onCover={() => setCover(row.id)} onEdit={() => openWriter(row.id, {cursor})} onHold={release => setHeld({ row, release })} paused={!!data?.layout_review}
      refresh={refresh} remove={tab!=='published' && removal.button([{kind:'content',id:row.id}],'删除作品：'+(row.title||'未命名图文'))}
      restore={focusId === row.id ? restoreCard : undefined} row={row}
      tab={tab} toggle={() => setSelected(selected === row.id ? null : row.id)} />)}
    {cover && <QuickCover close={() => setCover(null)} ctx={ctx} design={() => openWriter(cover, {cover:true, cursor})} id={cover}
      saved={refresh} />}
    <div className="flex gap-2">
      {data?.next && <Button onClick={() => { setCursor(data.next!); setSelected(null); setData(null) }} variant="outline">{status === 'in_progress' ? '下一页' : '更早记录'}</Button>}
      {cursor && <Button onClick={() => { setCursor(''); setSelected(null); setData(null) }} variant="ghost">返回最新</Button>}
    </div>
  </div>
}


interface ContentCardProps {
  paused: boolean
  restore?: (card: HTMLElement | null) => void
  onHold: (release: VerificationHold) => void
  remove:ReactNode
  ctx: PluginContext; row: Summary; tab: string; expanded: boolean; toggle: () => void
  refresh: () => Promise<unknown>; onEdit: () => void; onCover: () => void
}

function PublicationControls({ ctx, row, tab, refresh, paused }: Pick<ContentCardProps, 'ctx' | 'row' | 'tab' | 'refresh' | 'paused'>) {
  if (paused || queueLabel(row)) { return null }

  if (tab === 'pending' && !row.publication_state && ['scheduled', 'waiting_slot'].includes(row.release?.state || '')) {
    return <PublishNow ctx={ctx} refresh={refresh} row={row} />
  }

  const failed = Boolean(row.check_failed) || ['failed', 'blocked', 'cancelled', 'confirmed_not_published'].includes(row.publication_state || '')

  if (tab !== 'published' || (!row.can_retry && !failed)) {return null}

  return <RetryPublication ctx={ctx} id={row.id} needsConfirmation={!row.can_retry} pause={row.publish_pause} refresh={refresh} revision={row.action_revision} />
}

function ContentCard({ctx, row, tab, expanded, toggle, refresh, onEdit, onCover,remove, onHold, paused, restore}: ContentCardProps) {
  const progress = queueLabel(row)
  const editable = tab !== 'published' && !row.publication_state
  const hold = row.release?.state === 'awaiting_verification' ? row.release as VerificationHold : undefined
  const scheduled = ['scheduled', 'waiting_slot'].includes(row.release?.state || '')
  const published = hold && ['published', 'confirmed'].includes(hold.conflict.state)
  const approve = editable && !scheduled && !published

  return <article className="overflow-hidden rounded-xl border" data-content={row.id} ref={restore}>
    <CardSummary ctx={ctx} editable={editable} expanded={expanded} onCover={onCover} onEdit={onEdit} row={row}>
      <Button aria-expanded={expanded} onClick={toggle} size="sm" variant="link">
        {expanded ? '收起详情' : '展开全文和图片'}
      </Button>
      {expanded && <ContentPreview ctx={ctx} embedded={tab !== 'published'} identity={row.id} publication={tab === 'published'}
        publicationQueueLabel={progress} refresh={refresh} showApprove={!approve}
        snapshotKey={JSON.stringify([row.content_revision, row.publication_state, row.publication, row.checked_at, row.release,
          row.phone_feedback, row.source_signatures, row.material_problem])} />}
    </CardSummary>
    {hold && <PublicationConflict ctx={ctx} hold={hold} images={row.asset_ids.length} key={hold.revision} title={row.title || '未命名图文'} />}
    <div className="flex flex-wrap items-center justify-end gap-2 px-4 pb-3">
      {approve && !row.asset_ids?.length && <span className="mr-auto text-xs text-muted-foreground">添加封面后即可审核</span>}
      {remove}
      {editable && <SiteDistribution ctx={ctx} identity={row.id} />}
      <PublicationControls ctx={ctx} paused={paused} refresh={refresh} row={row} tab={tab} />
      {approve ? <ApproveContent ctx={ctx} onHold={onHold} refresh={refresh} row={row} /> :
        <Button aria-expanded={expanded} onClick={toggle} size="sm" variant="ghost">
          {expanded ? '收起详情' : published ? '查看审核详情' : editable ? '查看或调整排期' : '查看发布结果'}
        </Button>}
    </div>
  </article>
}

function CardSummary({ ctx, row, editable, onCover, onEdit, children, expanded }: {
  expanded: boolean; children: ReactNode; ctx: PluginContext; row: Summary; editable: boolean; onEdit: () => void; onCover: () => void
}) {
  const status = queueLabel(row) || contentStatus(row)

  return <div className="flex gap-4 p-4">
        <CardCover asset={row.asset_ids?.[0]} ctx={ctx} editable={editable} onCover={onCover} />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-start gap-3">
            <h2 className="min-w-0 flex-1 break-words font-semibold">{row.work_name || row.title || '未命名图文'}</h2>
            {!row.review_outcome && <ReviewProgress editable={editable} row={row} status={status} />}
            {editable && <Button onClick={onEdit} size="sm" variant="outline">编辑文章</Button>}
          </div>
          {row.work_name && row.work_name !== row.title && <p className="break-words text-sm">公开标题 · {row.title}</p>}
          {row.review_outcome && <ReviewProgress editable={editable} row={row} status={status} />}
          {!expanded && <p className="line-clamp-3 whitespace-pre-wrap text-sm text-muted-foreground">{row.excerpt}</p>}
          {children}
          <p className="text-xs text-muted-foreground">{formatTimestamp(row.created)}{row.release?.publish_at && ` · 计划发布时间：${formatTimestamp(row.release.publish_at)}`}</p>
          <ReviewDetail row={row} />
          <VerificationProgress row={row} />
          {row.material_problem&&<p className="text-sm text-destructive">{row.material_problem}</p>}
          {row.cover_error && row.review_outcome !== 'incomplete' && <div className="text-sm">待补封面<Problem error={row.cover_error}/></div>}
          {row.retry_error && <div className="text-sm">上次重试<Problem error={row.retry_error}/></div>}
          {row.publish_step && <p className="text-xs text-muted-foreground">步骤更新时间：{formatTimestamp(row.publish_step.at)}</p>}
          <PublicationWaiting waiting={row.release?.waiting} />
          {row.release?.state !== 'awaiting_verification' && row.release?.detail && <p className="text-sm">{row.release.detail}</p>}
        </div>
      </div>
}


interface RetryProps {
  ctx: PluginContext
  id: string
  revision?: string
  needsConfirmation: boolean
  pause?: string | null
  refresh: () => Promise<unknown>
}

function RetryPublication({ ctx, id, refresh, needsConfirmation, pause, revision }: RetryProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!busy) {return}
    // The HTTP call waits for the probe. Read the queue as soon as admission can be observed.
    const timer = setTimeout(() => void refresh(), 400)

    return () => clearTimeout(timer)
  }, [busy, refresh])

  if (pause) { return <p className="text-sm text-muted-foreground" role="status">{pause}</p> }

  async function retry() {
    if (needsConfirmation && !window.confirm('当前回执无法确认原帖是否已发布。已在平台确认未发布，并重新发布这篇稿件？')) {return}
    setBusy(true)
    setError('')

    try {
      const expected = needsConfirmation ? await confirmUnpublished(ctx, id, revision) : revision
      await ctx.rest(`/actions/${encodeURIComponent(id)}/retry`, {
        method: 'POST', body: revisionBody(expected), timeoutMs: PUBLICATION_RETRY_MS
      })
    } catch (reason) {
      setError(String(reason))
    } finally {
      try { await refresh() } finally { setBusy(false) }
    }
  }

  return <div>
    <Button disabled={busy} onClick={() => void retry()} size="sm">{busy ? '正在检查并重新排队…' : '重新发布'}</Button>
    {error && <p role="alert">{error}</p>}
  </div>
}

function CardCover({ctx, asset, editable, onCover}: {
  ctx: PluginContext; asset?: string; editable: boolean; onCover: () => void
}) {
  if (!asset && !editable) {return null}

  return <div className="w-20 shrink-0 space-y-1 self-start sm:w-24">
    <div className="grid aspect-[3/4] place-items-center overflow-hidden rounded-lg bg-muted/50">
      {asset ? <AssetImage className="size-full object-cover" ctx={ctx} id={asset} thumbnail /> :
        <span className="flex flex-col items-center gap-1 text-xs text-muted-foreground"><Codicon name="file-media" size={20}/>缺少封面</span>}
    </div>
    {editable && <Button className="w-full" onClick={onCover} size="sm" variant="outline">
      <span aria-hidden="true"><Codicon name={asset?'file-media':'add'} /></span>{asset ? '换封面' : '添加封面'}
    </Button>}
  </div>
}
