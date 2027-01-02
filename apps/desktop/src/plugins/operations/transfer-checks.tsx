import { Button, type CronBlueprintOwner, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { loadWorkspaces, ownerKey, type WorkspaceBusiness } from './workspace-state'

const labels = { publish: '发布', comment: '评论', reply: '回复', site_reply: '自定义网站回复', like: '点赞', follow: '关注', dm: '私信',
  publish_layout: '图文发布页面', comment_layout: '主动评论页面', trial_handoff: '手机试稿交接', draft_fill: '网页草稿填写' }

const states = { pending: '待核对', applied: '已提交', absent: '确认未提交', reviewed: '页面已核对', held: '已保留防重记录' }
type Decision = { action: 'resolve'; id: string; outcome: 'applied' | 'absent' } |
  { action: 'review_trial'; id: string; review: string; outcome: 'applied' | 'absent' } |
  { action: 'review_layout'; id: string; review: string }

interface Item {
  id: string
  day: string
  operation: keyof typeof labels
  reference: string
  topic: string
  title: string
  state: keyof typeof states
  identified: number
  reviewed: string
  awaiting_result?: boolean
  review?: string | null
  platform?: string
  can_clear?: boolean
}

interface Ledger {
  items: Item[]
  counts: Partial<Record<keyof typeof states, number>>
  page: number
}

interface Props {
  ctx: PluginContext
  business: WorkspaceBusiness
  epoch: number
  owner: CronBlueprintOwner
}

interface CheckProps {
  row: Item
  choice?: Decision
  busy: boolean
  choose: (value?: Decision) => void
  submit: (choice: Decision) => Promise<void>
}

function confirmation(choice: Decision, row: Item) {
  if (choice.action === 'review_trial') {
    return choice.outcome === 'applied'
      ? '已在目标平台核实发布？确认后保留相同样稿的防重记录，不会创建发布回执或指标。'
      : '请确认原电脑和手机均已停止交接，平台上没有这篇作品，接收应用中的副本也已清空。仅解除此记录的限制，不会重新传送。'
  }

  if (choice.action === 'review_layout') {
    const surface = row.operation === 'publish_layout' ? '图文编辑页的发布控件和稿件预览' : '原帖的评论输入框和发送控件'

    return `请在当前设备核对${surface}。确认后仅解除该页面的暂停，不会恢复业务、重新排期或发送内容。`
  }

  return choice.outcome === 'applied' ? '已核实原动作提交成功？将保留防重记录。' :
    '已核实原动作没有提交？确认后将解除这条记录的限制。'
}

function TrialCheck({row, busy, choose}: Pick<CheckProps, 'row' | 'busy' | 'choose'>) {
  const {id, review} = row

  if (!review) {return <p>请刷新迁移记录后核对试稿。</p>}

  return <>
    <p>请核对原手机和平台。看到传送成功不等于已发布。结果不明时请保留待核对状态。</p>
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={() => choose({action:'review_trial',id,review,outcome:'applied'})}
        size="sm" variant="outline">已在平台发布</Button>
      {row.can_clear && <Button disabled={busy} onClick={() => choose({action:'review_trial',id,review,outcome:'absent'})}
        size="sm" variant="outline">确认未发且已清空</Button>}
    </div>
    {!row.can_clear && <p>交接满两分钟后刷新，才能确认未发布。</p>}
  </>
}

function PendingCheck({ row, choice, busy, choose, submit }: CheckProps) {
  if (choice?.id === row.id) {
    return <div className="space-y-1">
      <p>{confirmation(choice, row)}确认后无法在此更改。</p>
      <div className="flex gap-2">
        <Button disabled={busy} onClick={() => choose()} size="sm" variant="outline">取消</Button>
        <Button disabled={busy} onClick={() => void submit(choice)} size="sm">
          {choice.action === 'review_layout' ? '确认页面可用' : '确认记录结果'}
        </Button>
      </div>
    </div>
  }

  if (row.operation === 'trial_handoff') {return <TrialCheck busy={busy} choose={choose} row={row} />}

  if (row.operation === 'publish_layout' || row.operation === 'comment_layout') {
    const review = row.review

    if (row.awaiting_result) {return <p>请先核对同一编号的原动作，结果不明时保持暂停。</p>}

    if (!review) {return <p>请刷新迁移记录后核对页面。</p>}

    return <Button disabled={busy} onClick={() => choose({ action: 'review_layout', id: row.id, review })}
      size="sm" variant="outline">核对页面</Button>
  }

  return <>
    {!row.identified && <p>旧记录缺少目标，请核对后再恢复业务。</p>}
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={() => choose({ action: 'resolve', id: row.id, outcome: 'applied' })}
        size="sm" variant="outline">已提交</Button>
      <Button disabled={busy} onClick={() => choose({ action: 'resolve', id: row.id, outcome: 'absent' })}
        size="sm" variant="outline">未提交</Button>
    </div>
  </>
}

function RecordSummary({ row }: { row: Item }) {
  const trial = row.operation === 'trial_handoff'
  const reported = trial && row.state === 'applied'
  const reference = row.operation === 'site_reply' ? '回复核对编号' : trial ? '核对编号' : '原记录编号前缀'

  return <>
    <p className="break-all">{row.topic} · {row.day} · {labels[row.operation]} · {reported ? '已登记发布' : states[row.state]}</p>
    {row.platform && <p className="break-all">试运营平台 · {row.platform}</p>}
    {row.operation === 'draft_fill' && <p>请到原网站检查草稿箱。迁移记录无法确认网站是否保存，也不会重新填写或发布。</p>}
    {row.title && <p className="break-all">{row.title}</p>}
    <p className="text-xs text-muted-foreground">{reference} {row.reference}{row.reviewed && ' · 已人工核对'}</p>
    {row.operation === 'site_reply' && row.state === 'pending' && (
      <p>请在原电脑的「消息处理」比对回复核对编号，再到原网站核实本人回复。结果不明时请保持待核对，勿重复发送。</p>
    )}
    {reported && <p>已保留同文防重记录，没有恢复试运营授权。此处显示的是原稿日期，发布结果来自人工登记。</p>}
  </>
}

export function TransferChecks({ ctx, business, epoch, owner }: Props) {
  const [ledger, setLedger] = useState<Ledger>()
  const [choice, setChoice] = useState<Decision>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<symbol | undefined>(undefined)
  useEffect(() => () => { request.current = undefined }, [])

  async function query(change: { action: 'list'; page: number } | Decision) {
    if (request.current || ownerKey(host.state.requestOwner.get()) !== ownerKey(owner)) { return }
    const token = Symbol()
    request.current = token
    setBusy(true)
    setError('')
    setChoice(undefined)

    try {
      const result = await ctx.rest<Ledger>('/workspaces/transfer-checks', {
        method: 'POST', owner, body: { business: business.id, epoch, ...change }
      })

      if (request.current !== token || ownerKey(host.state.requestOwner.get()) !== ownerKey(owner)) { return }
      setLedger(result)

      if (change.action !== 'list') { await loadWorkspaces(ctx, owner) }
    } catch {
      if (request.current === token) {
        setLedger(undefined)
        setError('未能确认最新状态。请刷新业务列表并重新查看记录，不要重复提交。')
      }
    } finally {
      if (request.current === token) {
        request.current = undefined
        setBusy(false)
      }
    }
  }

  const pending = ledger?.counts.pending ?? (ledger ? 0 : business.transfer_checks?.pending)
  const total = Object.values(ledger?.counts ?? {}).reduce((a, b) => a + b, 0)

  return <section aria-label="业务迁移核对" className="space-y-2 text-sm">
    <div className="flex flex-wrap items-center gap-2">
      <span>迁移记录 · {pending ? pending + ' 项待核对' : '无待核对项'}</span>
      <Button disabled={busy} onClick={() => void query({ action: 'list', page: 0 })} size="sm" variant="outline">
        {busy ? '正在读取…' : ledger ? '刷新迁移记录' : '查看迁移记录'}
      </Button>
      {ledger && <Button disabled={busy} onClick={() => { setLedger(undefined); setChoice(undefined) }} size="sm" variant="ghost">收起</Button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {ledger && <>
      <p>请先在原设备和平台核实结果。无法确认时保留待核对状态。记录结果不会发送内容、恢复授权或重新排期。</p>
      <ul className="divide-y">
        {ledger.items.map(row => <li className="space-y-1 py-2" key={row.id}>
          <RecordSummary row={row} />
          {row.state === 'pending' && <PendingCheck busy={busy} choice={choice} choose={setChoice} row={row} submit={query} />}
        </li>)}
      </ul>
      {total > 20 && <div className="flex items-center gap-2">
        <Button disabled={busy || !ledger.page} onClick={() => void query({ action: 'list', page: ledger.page - 1 })} size="sm" variant="outline">上一页</Button>
        <span>第 {ledger.page + 1} 页，共 {total} 条</span>
        <Button disabled={busy || (ledger.page + 1) * 20 >= total} onClick={() => void query({ action: 'list', page: ledger.page + 1 })} size="sm" variant="outline">下一页</Button>
      </div>}
    </>}
  </section>
}
