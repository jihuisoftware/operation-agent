import { Button, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type MetricSample, SampleTime } from './metric-samples'
import { scopePath } from './workspace-state'

interface Value {
  name: string
  value: number | null
  unit?: string
}

interface Reading extends Value, MetricSample {
  unavailable?: false
  day: string
  platform: string
  account_group: number
  definition: string
  window_hours: number
  action_id?: string
}

interface Retirement {
  withdrawn_at?: string | null
  superseded?: boolean
}

interface Evidence extends Retirement {
  business_id: string
  topic_id: string
  id: string
  items: (Reading | { unavailable: true })[]
}

export interface WeeklyDecision extends Retirement {
  id: string
  topic_id: string
  day: string
  topic: string
  judgment: string
  withdrawal_key?: string
  next_action?: string
  reconsider_if?: string
  evidence: Value[]
  evidence_count?: number
}

interface Props {
  ctx: PluginContext
  data: {
    weekly?: WeeklyDecision[]
    business_id: string
    epoch: number
    snapshot_version?: string
  }
  readOnly: boolean
  refresh: () => void
}

interface ItemProps extends Props {
  item: WeeklyDecision
}

function label(value: Value) {
  return value.name + ' ' + (value.value == null ? '缺少读数' : value.value + (value.unit || ''))
}

async function readEvidence({ ctx, data, item }: ItemProps) {
  const result = await ctx.rest<Evidence>(`/operator/weekly/${encodeURIComponent(item.id)}/evidence?target_topic=${encodeURIComponent(item.topic_id)}`)

  if (result.business_id !== data.business_id || result.topic_id !== item.topic_id || result.id !== item.id) {
    throw new Error('经营判断已变化，请刷新今日安排。')
  }

  return result
}

interface SourceProps extends ItemProps {
  onRetired: (status: Retirement) => void
}

function Sources(props: SourceProps) {
  const { item } = props
  const [evidence, setEvidence] = useState<Evidence>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const count = item.evidence_count
  const more = !!count && count > item.evidence.length

  async function inspect() {
    if (evidence) {
      setEvidence(undefined)

      return
    }

    setBusy(true)
    setError('')

    try {
      const result = await readEvidence(props)

      if (result.withdrawn_at || result.superseded) { props.onRetired(result) }
      setEvidence(result)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  return <div className="space-y-1 text-sm">
    <p className="text-muted-foreground">依据{more && `（前 ${item.evidence.length} 条）`} {item.evidence.map(label).join('、')}</p>
    {!!count && <Button aria-expanded={!!evidence} disabled={busy} onClick={() => void inspect()} size="sm" variant="link">
      {evidence ? '收起依据' : `核对引用读数 · ${count} 条`}
    </Button>}
    {error && <p role="alert">{error}</p>}
    {evidence && <>
      <p className="text-xs text-muted-foreground">按原判断的引用顺序列出。账号编号仅用于区分本次引用，不代表平台账号。</p>
      <ol className="space-y-2">
        {evidence.items.map((row, index) => row.unavailable
          ? <li key={index}>第 {index + 1} 条原读数已不可用</li>
          : <li className="break-words border-l pl-3" key={index}>
            <span className="font-medium">{label(row)}</span>
            <span> · {row.day} · {row.platform === 'xiaohongshu' ? '小红书' : row.platform} · 账号 {row.account_group}</span>
            <p>{row.definition} · 观察 {row.window_hours} 小时</p>
            <SampleTime sample={row} />
            {row.action_id && <Button onClick={() => host.navigate(scopePath('/content?tab=published&record=' + encodeURIComponent(row.action_id || ''), evidence))}
              size="sm" variant="link">查看原发布记录</Button>}
          </li>)}
      </ol>
    </>}
  </div>
}

function Judgment(props: ItemProps) {
  const { ctx, data, item, readOnly, refresh } = props
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [receipt, setReceipt] = useState<Retirement>()
  const [uncertain, setUncertain] = useState(false)
  const [notice, setNotice] = useState('')
  const withdrawn = item.withdrawn_at || receipt?.withdrawn_at
  const retired = !!withdrawn || item.superseded || receipt?.superseded
  const canWithdraw = !readOnly && !retired && !!item.withdrawal_key

  async function submit() {
    const result = await ctx.rest<{ id: string; withdrawn_at: string }>(`/operator/weekly/${encodeURIComponent(item.id)}/withdraw`, {
      method: 'POST', body: { target_topic: item.topic_id, epoch: data.epoch, revision: item.withdrawal_key }
    })

    if (result.id !== item.id || !result.withdrawn_at) { throw new Error('未取得原判断的撤回回执') }

    return { withdrawn_at: result.withdrawn_at, superseded: true }
  }

  async function resolve() {
    if (!canWithdraw || busy || (!confirming && !uncertain)) { return }
    setBusy(true)
    setNotice('')

    try {
      const check = () => readEvidence(props)
      const result = uncertain ? await check() : await submit().catch(check)

      setUncertain(false)

      if (result.withdrawn_at || result.superseded) { setReceipt(result) }
      else { setNotice('未查到撤回回执，请核对刷新后的判断。') }
    } catch {
      setUncertain(true)
    } finally {
      setBusy(false)
      setConfirming(false)
      refresh()
    }
  }

  return <article className="space-y-2 rounded-lg border p-3">
    <h3 className="font-medium">{item.day} · {item.topic}</h3>
    {withdrawn
      ? <p role="status">已撤回 · {formatTimestamp(withdrawn)}，后续研读不再沿用。</p>
      : retired && <p className="font-medium">指标已更新，本周判断已停用</p>}
    <p>{retired && '原判断 · '}{item.judgment}</p>
    {!retired && !uncertain && <>
      <p>下一步 {item.next_action}</p>
      <p>调整条件 {item.reconsider_if}</p>
    </>}
    <Sources {...props} key={data.snapshot_version} onRetired={setReceipt} />
    {notice && !retired && <p role="status">{notice}</p>}
    {uncertain && !retired && <div role="alert">
      撤回结果未确认，请先核对原判断。
      <Button disabled={busy || !canWithdraw} onClick={() => void resolve()} size="sm" variant="link">仅核对撤回结果</Button>
    </div>}
    {canWithdraw && !uncertain && (confirming
      ? <div className="space-y-2">
        <p>撤回后，后续研读与改排不再沿用此判断，也不会恢复更早的建议。同一周不会重新生成这条判断。原读数、历史日报和已确认的任务保留。</p>
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy} onClick={() => void resolve()} size="sm">确认撤回</Button>
          <Button disabled={busy} onClick={() => setConfirming(false)} size="sm" variant="ghost">取消</Button>
        </div>
      </div>
      : <Button onClick={() => setConfirming(true)} size="sm" variant="outline">撤回这条判断</Button>)}
  </article>
}

export function WeeklySummary(props: Props) {
  const { data } = props

  if (!data.weekly?.length) { return null }

  return <section className="space-y-2">
    <h2 className="font-medium">每周经营判断</h2>
    {data.weekly.map(item => <Judgment {...props} item={item}
      key={JSON.stringify([data.business_id, data.epoch, item.id, item.withdrawal_key, item.withdrawn_at, item.superseded])} />)}
  </section>
}
