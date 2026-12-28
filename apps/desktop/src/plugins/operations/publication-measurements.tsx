import { Button, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { Followup } from './measurement-evidence'
import { measurementMessage as message, rejected } from './measurement-requests'
import { PostReadings, type Reading } from './publication-readings'
import type { PublicationWeek, ReviewMetric } from './weekly-measurements'

interface View {
  key: string
  day: string
  today: string
  earliest_time: string
  timezone: string
  has_post_id: boolean
  items: Reading[]
  review_metric?: ReviewMetric
  publication_week?: PublicationWeek
}

interface Props {
  ctx: PluginContext
  identity: string
  binding: string
}

interface Receipt {
  state: 'missing' | 'recorded' | 'saved'
  later_sample?: boolean
}

const empty = { day: '', time: '', name: '', definition: '', unit: '', window_hours: '', value: '' }

const fields = [
  ['name', '指标名称', 'text', '例如有效咨询'],
  ['definition', '统计口径', 'text', '例如按访客去重'],
  ['window_hours', '观察时长（小时）', 'number', '例如 24'],
  ['value', '实际读数', 'number', '未知请勿填零'],
  ['unit', '单位（选填）', 'text', '例如次'],
  ['day', '观察日期', 'date', ''],
  ['time', '采样时刻（选填）', 'time', '']
] as const

interface PresetProps {
  view: View
  disabled: boolean
  reuse: (item: ReviewMetric) => void
}

function MeasurementPreset({ view, disabled, reuse }: PresetProps) {
  const prior = view.publication_week
  const metric = prior?.metric ?? view.review_metric

  if (!metric) { return null }

  return <div className="flex flex-wrap items-center gap-2 text-sm">
    <span>{prior ? `发布周 ${prior.week_start} 至 ${prior.week_end} · 目标版本 ${prior.revision}` : '本周指标'} · {metric.name} · {metric.definition} · {metric.window_hours} 小时{metric.unit && ' · ' + metric.unit}</span>
    <Button disabled={disabled} onClick={() => reuse(metric)} size="sm" type="button" variant="outline">{prior ? '沿用发布周口径' : '沿用本周口径'}</Button>
  </div>
}

interface SourcesProps {
  view: View
  after?: Followup
  evidence: { ctx: PluginContext; path: string; binding: string }
  disabled: boolean
  reuse: (item: Reading | ReviewMetric, after?: Followup) => void
  cancel: () => void
}

function MeasurementSources({ view, disabled, evidence, reuse, after, cancel }: SourcesProps) {
  const locked = disabled || !!after

  return <>
    <MeasurementPreset disabled={locked} reuse={reuse} view={view} />
    <PostReadings evidence={locked ? undefined : evidence} metrics={view.items}
      reuse={locked ? undefined : reuse} timezone={view.timezone} />
    {after && <div className="flex flex-wrap items-center gap-2 text-sm">
      <p>请补充晚于 {after.at} 的实际采样，同日需填写更晚的时刻。旧记录会保留。</p>
      <Button disabled={disabled} onClick={cancel} size="sm" type="button" variant="ghost">取消补充采样</Button>
    </div>}
  </>
}

export function PublicationMeasurements({ ctx, identity, binding }: Props) {
  const [open, setOpen] = useState(false)
  const [view, setView] = useState<View>()
  const [draft, setDraft] = useState(empty)
  const [after, setAfter] = useState<Followup>()
  const [busy, setBusy] = useState(false)
  const [uncertain, setUncertain] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const path = `/content/publications/${encodeURIComponent(identity)}/metrics`

  const minimums: Partial<Record<keyof typeof empty, string | number>> = {
    day: view?.day,
    time: view && draft.day === view.day ? view.earliest_time || undefined : undefined,
    window_hours: 1
  }

  async function read() {
    const next = await ctx.rest<View>(path)

    if (next.key !== binding) { throw new Error('原作品或账号已变化，请重新打开发布记录。') }
    setView(next)
    setDraft(previous => after ? previous : { ...previous, day: previous.day || next.today })
  }

  async function refresh() {
    setBusy(true)
    setNotice('')
    setError('')

    try {
      await read()
    } catch (reason) {
      setView(undefined)
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  async function record(verify: boolean) {
    if (busy || !view || (!verify && uncertain)) { return }
    const value = Number(draft.value)
    const hours = Number(draft.window_hours)

    if (!draft.value.trim() || !Number.isFinite(value) || Math.abs(value) >= 2 ** 53 || !Number.isSafeInteger(hours) || hours < 1) {
      setError('请填写有效读数和正整数观察时长。')

      return
    }

    const body = { ...draft, key: binding, value, window_hours: hours, ...(after && { after: after.snapshot }) }
    const check = () => ctx.rest<Receipt>(path + '/check', { method: 'POST', body })
    setBusy(true)
    setError('')
    setNotice('')

    try {
      // Transport loss after commit must never cause a second save.
      const result = verify ? await check() : await ctx.rest<Receipt>(path, { method: 'POST', body }).catch(reason => {
        if (rejected(reason)) { throw reason }

        return check()
      })

      if (result.state === 'missing') {
        setUncertain(false)
        setError('未查到本次读数，未自动重试。请核对数据后再决定是否保存。')

        return
      }

      if (result.state !== 'saved' && result.state !== 'recorded') { throw new Error('登记结果未知。') }
      setUncertain(false)
      const status = result.state === 'saved' ? '已登记公开指标。' : '已核对到相同读数，没有重复登记。'
      setNotice(status + (result.later_sample ? '同日已有更晚的采样，复盘优先使用较新读数。' : ''))
      setDraft(previous => ({ ...previous, value: '', time: '' }))
      setAfter(undefined)

      try {
        await read()
      } catch (reason) {
        setView(undefined)
        setError('读数已保存，列表刷新失败。' + message(reason))
      }
    } catch (reason) {
      const unresolved = !rejected(reason)
      setUncertain(unresolved)
      setError(unresolved ? '登记结果未确认，请先核对本次登记。' : message(reason))
    } finally {
      setBusy(false)
    }
  }

  function reuse(item: Reading | ReviewMetric, followup?: Followup) {
    if (!view) { return }
    setAfter(followup)
    setDraft({ ...empty, day: followup ? '' : view.today, name: item.name, definition: item.definition,
      unit: item.unit, window_hours: String(item.window_hours) })
    setNotice('已沿用指标口径，请填写本次实际读数和观察日期。')
    setError('')
  }

  return <section aria-label="原作品经营指标" className="space-y-3 rounded-lg border p-3">
    <div className="flex flex-wrap items-center gap-2">
      <Button aria-expanded={open} disabled={busy} onClick={() => {
        setOpen(!open)

        if (!open && !uncertain) { void refresh() }
      }} size="sm" type="button" variant="outline">{open ? '收起经营指标' : '登记经营指标'}</Button>
      {open && !uncertain && <Button disabled={busy} onClick={() => void refresh()} size="sm" type="button" variant="ghost">刷新指标</Button>}
    </div>
    {open && <>
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {notice && <p className="text-sm" role="status">{notice}</p>}
      {busy && <p className="text-xs" role="status">正在核对原作和读数…</p>}
      {view && <>
        <p className="text-xs text-muted-foreground">已绑定本次发布的账号和原稿{view.has_post_id ? '及平台作品编号' : '，未取得平台作品编号，仅按原稿归因'}。最多列出 12 种口径的最近读数。</p>
        <MeasurementSources after={after} cancel={() => {
          setAfter(undefined)
          setDraft({ ...empty, day: view.today })
          setNotice('')
          setError('')
        }} disabled={busy || uncertain} evidence={{ ctx, path, binding }} reuse={reuse} view={view} />
        <form className="space-y-3" onSubmit={event => { event.preventDefault(); void record(false) }}>
          <fieldset className="grid gap-3 sm:grid-cols-2" disabled={busy || uncertain}>
            <legend className="mb-2 text-sm font-medium">登记公开指标 · {view.timezone}</legend>
            {fields.map(([key, label, type, placeholder]) => <label className="grid min-w-0 gap-1 text-sm" key={key}>
              {label}
              <Input max={key === 'day' ? view.today : undefined} maxLength={200}
                min={minimums[key]}
                onChange={e => setDraft({ ...draft, [key]: e.target.value })}
                placeholder={placeholder} readOnly={!!after && ['name', 'definition', 'unit', 'window_hours'].includes(key)}
                required={key !== 'time' && key !== 'unit'} step={key === 'value' ? 'any' : undefined}
                type={type} value={draft[key]} />
            </label>)}
          </fieldset>
          <p className="text-xs text-muted-foreground">按主题时区填写。只知道日期可留空采样时刻。同日补录请用真实的新时刻，原读数会保留。仅填写可用于运营分析和模型研读的公开数据，不含访客信息。网页累计计数单独保留。</p>
          {uncertain
            ? <Button disabled={busy} onClick={() => void record(true)} size="sm" type="button" variant="outline">仅核对本次登记</Button>
            : <Button disabled={busy} size="sm" type="submit">{after ? '保存较新采样' : '保存公开指标'}</Button>}
        </form>
      </>}
    </>}
  </section>
}
