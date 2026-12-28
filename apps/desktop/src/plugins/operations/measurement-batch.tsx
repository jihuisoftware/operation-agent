import {
  Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, type PluginContext
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { entries, MeasurementFields, MeasurementPreview, type Readings } from './measurement-fields'
import {
  checkBatch, measurementMessage, previewBatch, rejected, saveBatch, type Selection
} from './measurement-requests'
import type { ReviewMetric, Work } from './weekly-measurements'

export interface BatchDescriptor {
  key: string
  timezone: string
}

export interface MeasurementProps {
  ctx: PluginContext
  refresh: () => void
  batch: BatchDescriptor
  metric: ReviewMetric
  topic: string
  topicId: string
  start: string
  today: string
  items: Work[]
}

interface FormProps extends MeasurementProps {
  after?: { snapshot: string; at: string }
  done: (message: string) => void
  close: () => void
}

export function MeasurementForm({ ctx, batch, items: current, topic, topicId, start, today, metric, done, close, after }: FormProps) {
  // Background plan refreshes may reorder rows, so preserve the reviewed order while editing.
  const [items] = useState(current)
  const [common, setCommon] = useState('')
  const [readings, setReadings] = useState<Readings>(new Map())
  const [selection, setSelection] = useState<Selection>()
  const [uncertain, setUncertain] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  function apply() {
    const next = new Map(readings)

    for (const item of items) {
      const row = next.get(item.action_id) ?? { day: '', time: '', value: '' }

      if (!row.day && item.day <= common && common <= today) {
        next.set(item.action_id, { ...row, day: common })
      }
    }

    setReadings(next)
  }

  async function preview() {
    if (busy || selection) {return}
    setBusy(true)
    setError('')

    try {
      setSelection(await previewBatch(ctx, {
        target_topic: topicId, week_start: start, key: batch.key, items: entries(items, readings),
        ...(after && { after: after.snapshot })
      }))
    } catch (reason) {
      setError(measurementMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function verify(value: Selection) {
    try {
      const result = await checkBatch(ctx, value)

      if (result.state === 'recorded') {
        done('已核对全部读数，无需重复登记。')

        return
      }

      setUncertain(false)
      setSelection(undefined)
      setError('还有 ' + result.missing!.length + ' 篇未查到相同读数。未自动重试，请核实后重新预览。')
    } catch {
      setUncertain(true)
      setError('登记结果未确认。请仅核对本批读数，不要再次保存。')
    }
  }

  async function confirm() {
    if (busy || !selection) {return}
    setBusy(true)
    setError('')

    try {
      if (uncertain) {
        await verify(selection)

        return
      }

      const result = await saveBatch(ctx, selection)
      done(result.state === 'saved' ? '已登记 ' + result.saved + ' 篇作品的经营指标。' : '已有相同读数，没有重复登记。')
    } catch (reason) {
      if (rejected(reason)) {
        setSelection(undefined)
        setError(measurementMessage(reason))
      } else {
        await verify(selection)
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog onOpenChange={open => { if (!open && !busy) {close()} }} open>
      <DialogContent bodyClassName="flex max-h-[85vh] flex-col" className="w-[94vw] max-w-3xl">
        <DialogHeader>
          <DialogTitle>{after ? '补充较新采样' : '批量登记经营指标'} · {topic}</DialogTitle>
          <DialogDescription>
            {start} 所在周 · {batch.timezone} · {metric.name} · {metric.definition} · 观察 {metric.window_hours} 小时
            {metric.unit && ' · 单位 ' + metric.unit}
            {after && <span className="mt-2 block">请登记晚于 {after.at} 的真实采样。同日补录须填写更晚的采样时刻。旧读数会保留。</span>}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto" key={selection ? 'preview' : 'entry'}>
          {selection ? <MeasurementPreview items={items} preview={selection} unit={metric.unit} /> :
            <fieldset disabled={busy}>
              <MeasurementFields apply={apply} change={(key, row) => setReadings(new Map(readings).set(key, row))} common={common}
                followup={!!after} items={items} readings={readings} today={today} update={setCommon} />
            </fieldset>}
        </div>
        <p className="text-xs text-muted-foreground">
          仅填写可用于运营分析和模型研读的公开数据。保存后将重新核对依赖这些读数的建议，不会改动已确认任务。
        </p>
        {error && <p role="alert">{error}</p>}
        <DialogFooter>
          <Button disabled={busy} onClick={close} variant="ghost">关闭</Button>
          {selection && !uncertain && <Button disabled={busy} onClick={() => setSelection(undefined)} variant="outline">返回修改</Button>}
          {selection
            ? <Button disabled={busy || (!uncertain && !selection.additions)} onClick={() => void confirm()}>
                {uncertain ? '仅核对本批读数' : '确认登记 ' + selection.additions + ' 篇'}
              </Button>
            : <Button disabled={busy} onClick={() => void preview()}>{after ? '预览新采样' : '预览本批读数'}</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function MeasurementBatch(props: MeasurementProps) {
  const [open, setOpen] = useState(false)
  const [notice, setNotice] = useState('')

  function done(message: string) {
    setOpen(false)
    setNotice(message)
    props.refresh()
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button onClick={() => { setNotice(''); setOpen(true) }} size="sm" variant="outline">批量登记读数</Button>
      {notice && <span className="text-sm" role="status">{notice}</span>}
      {open && <MeasurementForm {...props} close={() => setOpen(false)} done={done} />}
    </div>
  )
}
