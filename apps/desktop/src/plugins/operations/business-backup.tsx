import { Button, type CronBlueprintOwner, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { guardWorkspaceChange } from './workspace-navigation'
import { $workspaces, type OperationScope, ownerKey, scopeKey, scopePath } from './workspace-state'
import { type BackupDraft, checkBackupDrafts, type DraftCheck } from './writing/backup-drafts'

interface BackupProps {
  busy: boolean
  ctx: PluginContext
  onBusy: (busy: boolean) => void
}

interface Archive {
  location: string
  topics: number
  bytes: number
  pending?: number
}

function needsReview(check: DraftCheck) {
  return check.unavailable || check.drafts.length > 0
}

function resultText(result: Archive, before: DraftCheck, after: DraftCheck) {
  const checks = result.pending ? `${result.pending} 项迁移记录待核对，请检查原动作结果和页面暂停状态。` : ''

  const warning = needsReview(before) || needsReview(after)
    ? '本次仅备份后台数据，未包含本机未同步的修改。核对并保存草稿后，请重新备份。'
    : ''

  return `已校验 ${result.topics} 个主题，${(result.bytes / 1024 / 1024).toFixed(2)} MB。${checks}${warning}备份位于后台所在电脑 ${result.location}`
}

function stillSelected(owner: CronBlueprintOwner, scope: OperationScope) {
  const selected = $workspaces.get()[ownerKey(owner)]?.selected

  return ownerKey(owner) === ownerKey(host.state.requestOwner.get()) &&
    selected?.business_id === scope.business_id && selected.topic_id === scope.topic_id
}

function openDraft(owner: CronBlueprintOwner, scope: OperationScope, item: BackupDraft) {
  const path = '/create?' + new URLSearchParams({ [item.first ? 'new' : 'draft']: item.id })

  guardWorkspaceChange(owner, () => {
    if (stillSelected(owner, scope)) {
      host.navigate(scopePath(path, { business_id: scope.business_id, topic_id: item.topic }))
    }
  })
}

interface ReviewProps {
  owner: CronBlueprintOwner
  scope: OperationScope
  check: DraftCheck
  busy: boolean
  proceed?: () => void
}

function DraftReview({ owner, scope, check, busy, proceed }: ReviewProps) {
  const catalog = useValue($workspaces)[ownerKey(owner)]?.catalog

  const topics = new Map(catalog?.topics.filter(topic => topic.business_id === scope.business_id)
    .map(topic => [topic.id, topic]))

  return (
    <section aria-label="备份前核对草稿" className="space-y-2 text-sm">
      {check.unavailable && <p role="alert">无法完整读取本机草稿。请保留原电脑上的应用数据，核对后再迁移。</p>}
      {check.drafts.length > 0 && (
        <>
          <p role="alert">本业务有 {check.drafts.length} 篇草稿尚未确认同步。请先保存，再重新备份。</p>
          <ul className="max-h-60 space-y-2 overflow-auto">
            {check.drafts.map(item => {
              const topic = topics.get(item.topic)
              const label = item.pending ? '保存结果待核对' : item.first ? '本机暂存' : '有未同步修改'

              return (
                <li className="flex flex-wrap items-center gap-2" key={JSON.stringify([item.topic, item.id])}>
                  <span className="min-w-0 flex-1 break-words">{topic?.name || '原主题不可用'} · {item.title}</span>
                  <span className="text-muted-foreground">{label}</span>
                  {topic && !topic.archived && item.canOpen ? (
                    <Button aria-label={'打开草稿 · ' + item.title} disabled={busy}
                      onClick={() => openDraft(owner, scope, item)} size="sm" variant="link">
                      打开草稿
                    </Button>
                  ) : <span>{item.copies > 1 ? `${item.copies} 份本机修改，请逐个窗口核对` : '请在原主题和窗口核对'}</span>}
                </li>
              )
            })}
          </ul>
          {check.drafts.some(item => item.pending) && <p>打开待核对的草稿时，编辑器会重试原保存请求。</p>}
        </>
      )}
      {proceed && <Button disabled={busy} onClick={proceed} size="sm" variant="outline">仅备份后台已保存内容</Button>}
    </section>
  )
}

export function BusinessBackup({ ctx, busy, onBusy }: BackupProps) {
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const key = scope && scopeKey(owner, scope)
  const [review, setReview] = useState<{ key: string; check: DraftCheck; complete: boolean }>()
  const [message, setMessage] = useState('')
  const running = useRef<AbortController | null>(null)
  const current = review?.key === key ? review : undefined

  useEffect(() => {
    setReview(undefined)
    setMessage('')

    return () => { running.current?.abort() }
  }, [key, ctx])

  async function backup(accepted?: DraftCheck) {
    if (!scope || !key || busy || running.current || !stillSelected(owner, scope)) {return}

    const run = new AbortController()
    const live = () => !run.signal.aborted && stillSelected(owner, scope)
    const scan = () => checkBackupDrafts(ownerKey(owner), scope.business_id)
    running.current = run
    onBusy(true)
    setMessage('正在核对本机草稿…')

    try {
      const before = await scan()

      if (!live()) {return}

      if (needsReview(before) && JSON.stringify(accepted) !== JSON.stringify(before)) {
        setReview({ key, check: before, complete: false })
        setMessage(accepted ? '草稿状态已变化，请重新核对。' : '')

        return
      }

      setMessage('正在保存并校验备份…')
      const result = await ctx.rest<Archive>('/evidence-storage/backup', { method: 'POST', timeoutMs: 300000 })

      if (!live()) {return}

      const after = await scan()

      if (!live()) {return}
      setReview(needsReview(after) ? { key, check: after, complete: true } : undefined)
      setMessage(resultText(result, before, after))
    } catch (error) {
      if (live()) {setMessage(String(error))}
    } finally {
      running.current = null
      onBusy(false)
    }
  }

  return (
    <details className="space-y-2">
      <summary>备份整个业务</summary>
      <p>备份本业务各主题的设置、稿件、素材、经验和历史回执，不包含平台登录会话或仅在本机的修改。请先停止任务并暂停编辑，妥善保管备份。</p>
      {current && scope && (
        <DraftReview busy={busy} check={current.check} owner={owner} proceed={current.complete ? undefined : () => void backup(current.check)}
          scope={scope} />
      )}
      <Button disabled={busy || !scope} onClick={() => void backup()} variant="outline">
        {current && !current.complete ? '重新核对并备份' : '创建并校验本地备份'}
      </Button>
      {message && <p className="break-all" role="status">{message}</p>}
    </details>
  )
}
