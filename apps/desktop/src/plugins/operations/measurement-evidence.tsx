import {
  Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, type PluginContext
} from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { MeasurementForm, type MeasurementProps } from './measurement-batch'
import { measurementMessage } from './measurement-requests'
import type { ReviewMetric } from './weekly-measurements'

const sources = { registration: '原发布记录登记', import: '指标导入', other: '其他公开记录' }
const links = { manuscript: '按原稿', publication: '原稿与平台作品', action: '原稿与发布动作', both: '原稿、发布动作与平台作品' }
const surfaces = { web: '网页', app: '应用' }

interface Moment {
  day: string
  observed_at: string | null
}

interface Entry extends Moment {
  recorded_at: string | null
  value: number | null
  source: keyof typeof sources
  attribution: keyof typeof links
  surface: keyof typeof surfaces | null
  early: boolean
  current: boolean
  conflict: boolean
}

type Current = { state: 'missing' } | (Moment & ({ state: 'recorded'; value: number } | { state: 'conflict' | 'unknown' }))

interface Detail {
  snapshot: string
  timezone: string
  total: number
  page: number
  pages: number
  current: Current
  items: Entry[]
}

export interface Followup {
  snapshot: string
  at: string
}

interface Props {
  ctx: PluginContext
  path: string
  binding: { key: string; criterion: string } | { key: string; week_start: string; action_id: string; target_topic: string }
  title: string
  metric: Pick<ReviewMetric, 'name' | 'definition' | 'window_hours' | 'unit'>
  followup?: MeasurementProps
  onSupplement?: (after: Followup) => void
}

interface Page {
  page: number
  snapshot?: string
}

function moment(input: Moment, zone: string) {
  if (!input.observed_at) {return input.day + ' · 未填时刻'}

  return new Date(input.observed_at).toLocaleString('zh-CN', { timeZone: zone, timeZoneName: 'shortOffset' })
}

function validMoment(input: Moment) {
  return /^\d{4}-\d{2}-\d{2}$/.test(input.day) && (input.observed_at === null || Number.isFinite(Date.parse(input.observed_at)))
}

function validEntry(item: Entry) {
  return !!item && validMoment(item) && Object.hasOwn(sources, item.source) && Object.hasOwn(links, item.attribution) &&
    (item.recorded_at === null || Number.isFinite(Date.parse(item.recorded_at))) &&
    (item.surface === null || Object.hasOwn(surfaces, item.surface)) && (item.value === null || Number.isFinite(item.value)) &&
    [item.early, item.current, item.conflict].every(field => typeof field === 'boolean')
}

function validCurrent(item: Current) {
  return !!item && (item.state === 'missing' ||
    (validMoment(item) && (item.state === 'unknown' || item.state === 'conflict' ||
      (item.state === 'recorded' && Number.isFinite(item.value)))))
}

function validate(data: Detail, page: Page) {
  if (!data || !/^[a-f0-9]{64}$/.test(data.snapshot) || data.page !== page.page ||
    (page.snapshot && data.snapshot !== page.snapshot) || !Number.isSafeInteger(data.pages) || data.pages < page.page ||
    !Number.isSafeInteger(data.total) || data.total < 0 || !Array.isArray(data.items) || data.items.length > 10 ||
    !data.items.every(validEntry) || !validCurrent(data.current) || typeof data.timezone !== 'string') {
    throw Error('采样明细已变化，请重新查看。')
  }

  new Intl.DateTimeFormat('zh-CN', { timeZone: data.timezone })
}

function selected(current: Current, unit: string, zone: string) {
  if (current.state === 'missing') {return '暂无符合条件的采样。'}
  const time = moment(current, zone)

  if (current.state === 'recorded') {return '当前读数 ' + current.value + unit + ' · ' + time}

  return (current.state === 'conflict' ? '同一时刻读数冲突，暂不参与比较' : '当前采样缺少读数') + ' · ' + time
}

function EvidenceRow({ item, unit, zone }: { item: Entry; unit: string; zone: string }) {
  return (
    <li className="space-y-1 text-sm">
      <div className="flex flex-wrap items-baseline gap-2">
        <strong>{item.value === null ? '缺少读数' : item.value + unit}</strong>
        <span>{moment(item, zone)}</span>
        <span>{item.current ? '当前采样' : '历史采样'}{item.conflict && ' · 同刻冲突'}</span>
      </div>
      <p className="text-xs text-muted-foreground">
        观察日 {item.day} · {sources[item.source]}{item.surface && ' · ' + surfaces[item.surface]} · {links[item.attribution]}
        {item.recorded_at && ' · 入库于 ' + moment({ day: item.day, observed_at: item.recorded_at }, zone)}
      </p>
      {item.early && <p className="text-xs">早于原发布许可，周复盘不采用。</p>}
    </li>
  )
}

function History({ ctx, path, binding, title, metric, followup, onSupplement, close, done }: Props & {
  close: () => void
  done: (status: string) => void
}) {
  const [query, select] = useState<Page>({ page: 1 })
  const [data, setData] = useState<Detail>()
  const [error, setError] = useState('')
  const [after, setAfter] = useState<Followup>()
  const [request] = useState(binding)

  useEffect(() => {
    let active = true
    setData(undefined)
    setError('')
    void ctx.rest<Detail>(path, { method: 'POST', body: { ...request, ...query } }).then(result => {
      if (active) {
        validate(result, query)
        setData(result)
      }
    }).catch(reason => {
      if (active) {setError(measurementMessage(reason))}
    })

    return () => { active = false }
  }, [ctx, path, query, request])

  if (after && followup) {
    return <MeasurementForm {...followup} after={after} close={close} done={done} />
  }

  const current = data?.current
  const pending = current && (current.state === 'unknown' || current.state === 'conflict') ? current : undefined

  return (
    <Dialog onOpenChange={open => {if (!open) {close()}}} open>
      <DialogContent bodyClassName="flex max-h-[85vh] flex-col" className="w-[94vw] max-w-2xl">
        <DialogHeader>
          <DialogTitle>采样明细 · {title}</DialogTitle>
          <DialogDescription>
            {metric.name} · {metric.definition} · 观察 {metric.window_hours} 小时{metric.unit && ' · 单位 ' + metric.unit}
          </DialogDescription>
        </DialogHeader>
        {error && <p role="alert">{error}</p>}
        {!error && !data && <p role="status">正在核对原作和采样记录…</p>}
        {data && <>
          <p className="text-sm">{selected(data.current, metric.unit, data.timezone)}</p>
          <p className="text-xs text-muted-foreground">共 {data.total} 条 · {data.timezone}。先比较观察日期，同日优先采用有明确时刻的较新读数。只记录日期时按入库先后核对。</p>
          <ol aria-label="同口径采样" className="min-h-0 flex-1 space-y-3 overflow-y-auto">
            {data.items.map((item, index) => <EvidenceRow item={item} key={index} unit={metric.unit} zone={data.timezone} />)}
          </ol>
          {data.pages > 1 && <div className="flex flex-wrap items-center gap-2 text-sm">
            <Button disabled={data.page === 1} onClick={() => select({ page: data.page - 1, snapshot: data.snapshot })} size="sm" variant="outline">上一页采样</Button>
            第 {data.page} 页，共 {data.pages} 页
            <Button disabled={data.page >= data.pages} onClick={() => select({ page: data.page + 1, snapshot: data.snapshot })} size="sm" variant="outline">下一页采样</Button>
          </div>}
        </>}
        <DialogFooter>
          <Button onClick={close} variant="ghost">关闭</Button>
          <Button onClick={() => select({ page: 1 })} variant="outline">刷新采样</Button>
          {(followup || onSupplement) && data && pending && (
            <Button onClick={() => {
              const next = { snapshot: data.snapshot, at: moment(pending, data.timezone) }

              if (onSupplement) {
                onSupplement(next)
                close()
              } else {
                setAfter(next)
              }
            }}>补充较新采样</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function MeasurementEvidence(props: Props) {
  const [open, setOpen] = useState(false)
  const [notice, setNotice] = useState('')

  function done(status: string) {
    setNotice(status)
    setOpen(false)
    props.followup?.refresh()
  }

  return <>
    <Button onClick={() => { setNotice(''); setOpen(true) }} size="sm" type="button" variant="link">查看采样明细</Button>
    {notice && <span role="status">{notice}</span>}
    {open && <History {...props} close={() => setOpen(false)} done={done} />}
  </>
}
