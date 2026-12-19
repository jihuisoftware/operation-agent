import { Button, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type OperationScope, scopePath } from '../workspace-state'

import { number, timestamp } from './data'

const reasons = {
  waiting: '等待回执', timeout: '超过核对时限', interrupted: '进程已中断', partial: '用量不完整',
  missing: '未收到用量', confirmed: '已确认', recovered: '已补记', refused: '鉴权被拒', legacy: '历史记录',
  unmatched: '无法确认回执归属'
}

interface Entry {
  id: string
  state: 'pending' | 'confirmed' | 'unknown'
  reason: keyof typeof reasons
  tokens: number
  amount: number | null
  currency: string | null
  attempts: number | null
  reserved: number | null
  deadline: number | null
}

interface Report {
  day: string
  page: number
  has_more: boolean
  items: Entry[]
  other_days: { day: string; unknown: number }[]
  summary: {
    reservations: number
    tokens: number
    pending: number
    unknown: number
    missing_price: number
    amounts: Record<string, string>
  }
}

interface Props {
  ctx: PluginContext
  scope: OperationScope
  readOnly: boolean
  onChange: () => void
}

function Summary({ summary }: Pick<Report, 'summary'>) {
  const amounts = Object.entries(summary.amounts).map(([currency, amount]) => amount + ' ' + currency)

  return <div className="space-y-1">
    <p>共 {number(summary.reservations)} 次预留 · 已知 {number(summary.tokens)} Token · {number(summary.pending)} 次等待中 · {number(summary.unknown)} 次用量待核对</p>
    <p>已知费用 {amounts.join('、') || '暂无金额回执'} · {number(summary.missing_price)} 次费用不完整</p>
    <p className="text-xs text-muted-foreground">同一预留下的多次请求只合计已确认的用量。缺少金额或币种时不估价，不同币种分别统计。</p>
  </div>
}

function detail(row: Entry) {
  const time = row.reserved ? formatTimestamp(timestamp(row.reserved)) : '时间未知'
  const amount = row.amount !== null && row.currency ? String(row.amount) + ' ' + row.currency : '费用未知'
  const partial = (row.attempts ?? 0) > 1 && row.amount !== null
  const usage = row.state !== 'confirmed' && !row.tokens ? '用量未知' : '已知 ' + number(row.tokens) + ' Token'

  return time + ' · ' + usage + ' · ' + (partial ? '部分费用 ' : '') + amount
}

export function BudgetReceipts({ ctx, scope, readOnly, onChange }: Props) {
  const [report, setReport] = useState<Report>()
  const [day, setDay] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const current = useRef<symbol | undefined>(undefined)
  useEffect(() => () => { current.current = undefined }, [])

  async function load(date = '', page = 0, id?: string) {
    if (current.current || (id && readOnly)) { return }
    const key = Symbol()
    current.current = key
    setBusy(true)
    setError('')
    setNotice('')

    try {
      const base = '/model-budget/receipts'

      if (id) {
        const result = await ctx.rest<{ state: Entry['state']; tokens: number }>(scopePath(base, scope), {
          method: 'POST', body: { id, day: date }
        })

        if (current.current !== key) { return }
        setNotice(result.state === 'confirmed' ? '已核对原记录，确认用量为 ' + number(result.tokens) + ' Token。' :
          '仍缺少完整用量回执，已保留原记录。')
        onChange()
      }

      const params = new URLSearchParams({ page: String(page) })

      if (date) { params.set('day', date) }
      const data = await ctx.rest<Report>(scopePath(base + '?' + params, scope))

      if (current.current !== key) { return }
      setReport(data)
      setDay(data.day)
    } catch {
      if (current.current === key) { setError('无法读取最新用量，请检查主题和日期后重新查询。') }
    } finally {
      if (current.current === key) {
        current.current = undefined
        setBusy(false)
      }
    }
  }

  return <section aria-label="主题用量回执" className="col-span-full space-y-3 border-t pt-3">
    <div className="flex flex-wrap items-center gap-2">
      <Button disabled={busy} onClick={() => void load()} size="sm" variant="outline">{report ? '查看今天' : '查看用量回执'}</Button>
      {report && <>
        <input aria-label="主题计费日期" className="rounded border bg-background px-2 py-1" disabled={busy}
          onChange={event => setDay(event.target.value)} type="date" value={day} />
        <Button disabled={busy || !day} onClick={() => void load(day)} size="sm" variant="outline">按日期查询</Button>
      </>}
    </div>
    {busy && <p role="status">正在核对本机用量记录…</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {report && <>
      <h4 className="font-medium">{report.day} · 当前主题模型预算</h4>
      <Summary summary={report.summary} />
      {report.other_days.length > 0 && <select aria-label="其他待核对日期" className="rounded border bg-background p-1" disabled={busy}
        onChange={event => void load(event.target.value)} value="">
        <option disabled value="">其他待核对日期</option>
        {report.other_days.map(item => <option key={item.day} value={item.day}>{item.day} · {item.unknown} 次</option>)}
      </select>}
      <p className="text-xs text-muted-foreground">到期后转入待核对，原调用仍可能返回。核对只读取原任务的本机回执，不会重新调用模型。</p>
      <ul className="divide-y">
        {report.items.map(row => <li className="flex flex-wrap items-center justify-between gap-2 py-2" key={row.id}>
          <div>
            <p>{reasons[row.reason]} · 编号末尾 {row.id.slice(-10)}</p>
            <p className="text-xs text-muted-foreground">{detail(row)}</p>
            {row.state === 'pending' && row.deadline && <p className="text-xs">核对时限 {formatTimestamp(timestamp(row.deadline))}</p>}
          </div>
          {row.state === 'unknown' && !readOnly &&
            <Button disabled={busy} onClick={() => void load(report.day, 0, row.id)} size="sm" variant="outline">核对本机回执</Button>}
        </li>)}
      </ul>
      {(report.page > 0 || report.has_more) && <div className="flex items-center gap-2">
        <Button disabled={busy || !report.page} onClick={() => void load(report.day, report.page - 1)} size="sm" variant="outline">上一页</Button>
        <span>第 {report.page + 1} 页</span>
        <Button disabled={busy || !report.has_more} onClick={() => void load(report.day, report.page + 1)} size="sm" variant="outline">下一页</Button>
      </div>}
    </>}
  </section>
}
