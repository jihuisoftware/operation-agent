import { Button, type CronBlueprintOwner, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { loadWorkspaces, ownerKey, type WorkspaceBusiness } from './workspace-state'

const labels = { publish: '发布', comment: '评论', reply: '回复', like: '点赞', follow: '关注', dm: '私信' }
const states = { pending: '待核对', applied: '已提交', absent: '确认未提交' }
type Outcome = 'applied' | 'absent'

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

export function TransferChecks({ ctx, business, epoch, owner }: Props) {
  const [ledger, setLedger] = useState<Ledger>()
  const [choice, setChoice] = useState<{ id: string; outcome: Outcome }>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<symbol | undefined>(undefined)
  useEffect(() => () => { request.current = undefined }, [])

  async function query(change: { action: 'list'; page: number } | { action: 'resolve'; id: string; outcome: Outcome }) {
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

      if (change.action === 'resolve') { await loadWorkspaces(ctx, owner) }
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
          <p className="break-all">{row.topic} · {row.day} · {labels[row.operation]} · {states[row.state]}</p>
          {row.title && <p className="break-all">{row.title}</p>}
          <p className="text-xs text-muted-foreground">原记录编号前缀 {row.reference}{row.reviewed && ' · 已人工核对'}</p>
          {!row.identified && row.state === 'pending' && <p>旧记录缺少目标，请核对后再恢复业务。</p>}
          {row.state === 'pending' && (choice?.id === row.id ? <div className="space-y-1">
            <p>{choice.outcome === 'applied' ? '已核实原动作提交成功？将保留防重记录。' :
              '已核实原动作没有提交？确认后将解除这条记录的限制。'}确认后无法在此更改。</p>
            <div className="flex gap-2">
              <Button disabled={busy} onClick={() => setChoice(undefined)} size="sm" variant="outline">取消</Button>
              <Button disabled={busy} onClick={() => void query({ action: 'resolve', ...choice })} size="sm">确认记录结果</Button>
            </div>
          </div> : <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={() => setChoice({ id: row.id, outcome: 'applied' })} size="sm" variant="outline">已提交</Button>
            <Button disabled={busy} onClick={() => setChoice({ id: row.id, outcome: 'absent' })} size="sm" variant="outline">未提交</Button>
          </div>)}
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
