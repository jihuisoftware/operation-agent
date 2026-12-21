import { Button, ConfirmDialog, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { DraftChoice } from './android-draft'
import { type DuplicateHandoff, type Handoff, OriginalOnly, PendingCopy, ReportedTrials, type TrialReceipt, TrialReport, type TrialSighting } from './trial-report'

interface Trial extends DraftChoice {
  day: string
  title: string
  platform: string
  held: boolean
  can_clear: boolean
  transfer_block?: 'pending' | 'applied'
  handoff?: Handoff
  duplicate_handoff?: DuplicateHandoff
  unverified_handoff?: boolean
  sightings?: TrialSighting[]
}

interface Trials {
  items: Trial[]
  reported?: TrialReceipt[]
}

interface Props {
  ctx: PluginContext
  account: string
  topic: string
  epoch: number
  busy: boolean
  send: (choice: DraftChoice) => Promise<void>
}

const endpoint = '/workspaces/phone-draft'

export function AndroidTrial({ ctx, account, epoch, topic, busy, send }: Props) {
  const [query, setQuery] = useState(0)
  const [page, setPage] = useState<Trials & { ctx: PluginContext; signal: AbortSignal }>()
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<Trial>()
  const [saving, setSaving] = useState(false)
  const items = page?.ctx === ctx ? page.items : undefined
  const refresh = () => setQuery(value => value + 1)

  useEffect(() => {
    if (!query) {return}
    const controller = new AbortController()
    const { signal } = controller
    setPage(undefined)
    setSelected(undefined)
    setError('')
    setSaving(false)
    void ctx.rest<Trials>(endpoint, {
      method: 'POST', body: { action: 'trial_list', account, epoch }
    }).then(result => {
      if (!signal.aborted) { setPage({ ctx, signal, items: result.items, reported: result.reported }) }
    }).catch(() => {
      if (!signal.aborted) { setError('无法读取试运营样稿，请检查业务、写稿权限和后台版本后刷新。') }
    })

    return () => controller.abort()
  }, [ctx, account, epoch, topic, query])

  async function act(row: Trial, report?: Record<string, string>) {
    if (busy || saving || !page || page.signal.aborted || !items?.includes(row)) {return}
    const { signal } = page
    const { id, revision } = row
    setSaving(true)
    setSelected(undefined)

    try {
      if (report && row.held && row.handoff) {
        const body = { ...report, action: 'release', target_topic: topic, revision: 0, epoch }
        const receipt = await ctx.rest<{ content_id: string; after_handoff: boolean }>('/operator/trials/' + id, {method:'POST',body})

        if (receipt.content_id !== id || !receipt.after_handoff) {throw new Error('登记未确认')}
      } else if (row.held) {
        const body = { action: 'trial_clear', account, epoch, id, revision }
        const result = await ctx.rest<{ state: string }>(endpoint, { method: 'POST', body })

        if (result.state !== 'cleared') {throw new Error('尚未解除')}
      } else {
        await send({ id, revision, trial: true })
      }

      if (!signal.aborted) {refresh()}
    } catch {
      if (!signal.aborted) {
        setPage(undefined)
        setError(report ? '登记未确认。请刷新试运营样稿，检查已登记记录、作品链接和账号。不要再次发布。' :
          '交接结果未确认，请刷新后核对原手机和平台。')
        setSaving(false)
      }
    }
  }

  if (!query) {
    return <Button disabled={busy} onClick={refresh} size="sm" variant="outline">交接试运营样稿</Button>
  }

  return <section aria-label="交接试运营样稿" className="space-y-2">
    <p>仅限已选择人工发布的试运营平台。在第 7 至 10 版「营运收件」打开稿件预览，点「接收人工试运营样稿」。手机可将全文交给你选择的应用。</p>
    {error && <p role="alert">{error}</p>}
    {!items && !error && <p role="status">正在核对试运营状态…</p>}
    {items?.length === 0 && <p>当前没有可交接的人工试运营样稿。</p>}
    {items?.map(row => <div className="space-y-1" key={row.id}>
      <p className="break-all">{row.day} · {row.platform} · {row.title} · {row.revision.slice(0, 8)}</p>
      {row.unverified_handoff ? <p role="status">无法核实交接时的原稿。请保留记录并核对原手机和平台，勿重新发布。</p> :
        row.duplicate_handoff ? <PendingCopy original={row.duplicate_handoff} /> : row.transfer_block ? <p>{row.transfer_block === 'pending'
        ? '相同样稿在迁移前已交接，结果不明。请在「业务与主题」点「查看迁移记录」，核对原手机及平台。'
        : '迁移记录显示相同样稿已发布，不能再次传送。'}</p> : row.held ? <>
        {row.handoff?.reconcile_only && <OriginalOnly />}
        <p>手机交接待核对。请先查看原手机和平台，结果不明时不要重发。</p>
        {row.sightings?.length ? <p role="status">有 {row.sightings.length} 个同文网址，请展开登记表核对。仅凭同文不能确认已发布。</p> : null}
        {row.handoff ? <details key={row.revision}>
          <summary className="cursor-pointer font-medium">登记已发布作品</summary>
          <fieldset disabled={busy || saving}>
            <TrialReport day={row.day} evidence={row.sightings ? { revision: row.revision, sightings: row.sightings } : undefined}
              handoff={row.handoff} submit={fields => act(row, fields)} />
          </fieldset>
        </details> : <p>若已发布，请到试运营样稿登记公开作品链接。</p>}
        {row.can_clear ? <Button disabled={busy || saving} onClick={() => setSelected(row)} size="sm" variant="outline">
          核对未发并解除交接
        </Button> : <p>交接满两分钟后刷新，确认未发且已清空才能解除。</p>}
      </> : <Button disabled={busy || saving} onClick={() => void act(row)} size="sm">交给这部手机</Button>}
    </div>)}
    {items && page?.reported && <ReportedTrials items={page.reported} />}
    <Button disabled={busy || saving} onClick={refresh} size="sm" variant="outline">刷新试运营样稿</Button>
    <Button disabled={busy || saving} onClick={() => setQuery(0)} size="sm" variant="ghost">收起样稿</Button>
    {selected && items?.includes(selected) && <ConfirmDialog
      confirmLabel="确认未发且已清空" description={`${selected.platform} · ${selected.title}。${selected.sightings?.length ? '请逐一核对同文网址，确认不是这次发布的作品。' : ''}请先核对平台未发布，关闭手机分享并清空接收应用的草稿。解除交接不会恢复试运营，也不能撤回已有副本。`}
      dismissOnConfirm onClose={() => setSelected(undefined)} onConfirm={() => void act(selected)}
      open title="确认未发布，解除本次交接？" />}
  </section>
}
