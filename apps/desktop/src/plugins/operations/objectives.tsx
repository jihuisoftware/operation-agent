import { Button, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type ReviewMetric, ReviewMetricEditor } from './weekly-measurements'

const goals = {
  quarter: '季度方向',
  month: '本月目标',
  week: '本周重点',
  experiment: '本周只改变哪一项',
  measure: '复盘日期与观察指标',
  stop: '哪些变化意味着要停止试验'
}

const design = {
  voice: '品牌语气',
  colors: '品牌配色',
  typography: '字体与标题层级',
  composition: '构图、摄影与留白',
  avoid: '避免使用',
  platform_style: '各平台的风格要求'
}

export interface Direction extends Partial<Record<keyof typeof goals | keyof typeof design, string>> {
  day?: string
  revision: number
  review_metric?: ReviewMetric | null
}
interface Props {
  ctx: PluginContext
  initial: Direction
  epoch: number
  disabled: boolean
  refresh: () => void
}

export function Objectives({ ctx, initial, epoch, disabled, refresh }: Props) {
  const [draft, setDraft] = useState<Direction>()
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const value = draft ?? initial
  const stale = initial.revision > value.revision
  const metric = value.review_metric
  const incomplete = metric && (!metric.name.trim() || !metric.definition.trim() || !Number.isSafeInteger(metric.window_hours) || metric.window_hours < 1)

  const save = async () => {
    setBusy(true)

    try {
      await ctx.rest('/operator/objectives', { method: 'POST', body: { ...value, epoch } })
      setNotice('经营目标与视觉档案已保存，已开始和已决定的任务保持不变')
      setDraft(undefined)
      refresh()
    } catch (e) {
      setNotice(String(e))
      refresh()
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="space-y-3">
      <summary>经营目标与视觉档案 · {initial.revision ? '版本 ' + initial.revision : '尚未设置'}</summary>
      <p className="text-muted-foreground">
        上次设定于 {initial.day || '—'}
        。按自然季度、月和周生效，跨期后重新确认。品牌与视觉要求长期生效，清空后保存即可撤销。
      </p>
      <fieldset className="grid gap-3 sm:grid-cols-2" disabled={disabled || busy}>
        {(Object.entries({ ...goals, ...design }) as [keyof typeof goals | keyof typeof design, string][]).map(
          ([k, name]) => (
            <label className="grid gap-1" key={k}>
              {name}
              <Input
                maxLength={240}
                onChange={e => setDraft({ ...value, [k]: e.target.value })}
                value={value[k] ?? ''}
              />
              {stale && <span>最新内容 · {initial[k] || '未设置'}</span>}
            </label>
          )
        )}
        <ReviewMetricEditor metric={metric} onChange={review_metric => setDraft({ ...value, review_metric })} />
        {incomplete && <p className="text-xs sm:col-span-2">请填写指标名称、口径和正整数观察时长。</p>}
      </fieldset>
      {stale ? (
        <div role="alert">
          目标已变化，修改仍保留。
          <p>最新复盘指标 · {initial.review_metric ? `${initial.review_metric.name} · ${initial.review_metric.definition} · ${initial.review_metric.window_hours} 小时` : '未启用'}</p>
          <Button onClick={() => setDraft({ ...value, revision: initial.revision })} variant="link">
            核对后保留我的版本
          </Button>
          <Button onClick={() => setDraft(undefined)} variant="link">
            读取最新版
          </Button>
        </div>
      ) : (
        <Button disabled={!draft || disabled || busy || !!incomplete} onClick={() => void save()}>
          保存并确认本期目标
        </Button>
      )}
      {notice && <p role="status">{notice}</p>}
    </details>
  )
}
