import { Button, host, Input, type PluginContext } from '@hermes/plugin-sdk'

import { type BatchDescriptor, MeasurementBatch } from './measurement-batch'
import { MeasurementEvidence } from './measurement-evidence'
import { scopePath } from './workspace-state'

export interface ReviewMetric {
  name: string
  definition: string
  unit: string
  window_hours: number
  weekday: number
}

export interface Work {
  action_id: string
  title: string
  day: string
  state: 'missing' | 'unknown' | 'conflict' | 'recorded'
  observed_day?: string
  value?: number
}

interface Topic {
  topic_id: string
  topic: string
  today: string
  batch?: BatchDescriptor
  evidence_key?: string
}

export interface PublicationWeek {
  week_start: string
  week_end: string
  revision: number
  metric: ReviewMetric
}

type Results = Topic & (
  { unavailable: true } |
  { unavailable?: false; items: Work[]; pending: number; recorded: number }
)

export type MeasurementReview = Results & { week_start: string; revision: number; review_on: string; due: boolean }
export type ClosedReview = Results & PublicationWeek

const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

interface EditorProps {
  metric?: ReviewMetric | null
  onChange: (value: ReviewMetric | null) => void
}

export function ReviewMetricEditor({ metric, onChange }: EditorProps) {
  return <div className="space-y-2 sm:col-span-2">
    <label className="flex items-center gap-2 font-medium">
      <input checked={!!metric} onChange={event => onChange(event.target.checked
        ? { name: '', definition: '', unit: '', weekday: 7, window_hours: 0 }
        : null)} type="checkbox" />
      在今日安排提醒本周指标复盘
    </label>
    {metric && <>
      <p className="text-xs text-muted-foreground">按各主题的自然周核对本周小红书发布记录。口径随经营目标提供给助手，提醒不会读取网页或自动填数。取消勾选并保存即可停用。</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="grid gap-1">复盘指标名称
          <Input maxLength={200} onChange={e => onChange({ ...metric, name: e.target.value })} placeholder="例如有效咨询" value={metric.name} />
        </label>
        <label className="grid gap-1">复盘统计口径
          <Input maxLength={200} onChange={e => onChange({ ...metric, definition: e.target.value })} placeholder="例如按访客去重" value={metric.definition} />
        </label>
        <label className="grid gap-1">复盘观察时长（小时）
          <Input min={1} onChange={e => onChange({ ...metric, window_hours: Number(e.target.value) })} placeholder="例如 24" step={1} type="number" value={metric.window_hours || ''} />
        </label>
        <label className="grid gap-1">复盘单位（选填）
          <Input maxLength={200} onChange={e => onChange({ ...metric, unit: e.target.value })} placeholder="例如次" value={metric.unit} />
        </label>
        <label className="grid gap-1">本周从哪天开始提醒
          <select className="rounded border bg-background p-2" onChange={e => onChange({ ...metric, weekday: Number(e.target.value) })} value={metric.weekday}>
            {weekdays.map((name, i) => <option key={name} value={i + 1}>{name}</option>)}
          </select>
        </label>
      </div>
    </>}
  </div>
}

interface EntryProps {
  ctx: PluginContext
  refresh: () => void
}

interface ListProps extends EntryProps {
  day: string
  loadError: string
  plan: {
    active: boolean
    business_id: string
    objectives?: { revision: number; review_metric?: ReviewMetric | null }
    measurement_reviews?: MeasurementReview[]
    measurement_history?: ClosedReview[]
  }
}

const gaps = { missing: '待登记', unknown: '缺少读数', conflict: '读数冲突，待核对' }

function status(item: Work, unit: string) {
  return item.state === 'recorded' ? `${item.value}${unit} · ${item.observed_day}` : gaps[item.state]
}

export function WeeklyMeasurements({ day, loadError, plan, ctx, refresh }: ListProps) {
  const goals = plan.objectives
  const metric = goals?.review_metric

  if (day || loadError || !plan.active || !metric || !plan.measurement_reviews) { return null }
  const current = plan.measurement_reviews.filter(group => group.revision === goals.revision)

  if (!current.length) { return null }
  const due = current.reduce((n, group) => n + (group.due && !group.unavailable ? group.pending : 0), 0)

  return <section aria-label="本周指标复盘" className="space-y-2 rounded-lg border p-3">
    <h3 className="font-medium">本周指标复盘 · {metric.name}{due > 0 && <span> · {due} 篇待核对</span>}</h3>
    <p className="text-xs text-muted-foreground">{metric.definition} · 观察 {metric.window_hours} 小时{metric.unit && ' · 单位 ' + metric.unit}。提醒按周历显示，请核对每篇作品的实际观察时长后再登记。</p>
    {current.map(group => <ReviewGroup business={plan.business_id} ctx={ctx} group={group} key={group.topic_id} metric={metric} refresh={refresh} />)}
  </section>
}

export function MeasurementHistory({ day, loadError, plan, ctx, refresh }: ListProps) {
  const groups = plan.measurement_history

  if (loadError || !plan.active || !groups?.length) { return null }

  return <section aria-label="按发布周复盘" className="space-y-2 rounded-lg border p-3">
    <h3 className="font-medium">{day ? '所选日期的发布周' : '上周作品复盘'}</h3>
    <p className="text-xs text-muted-foreground">按发布周最后确认的口径核对，包含之后补录的读数。在「查看运营日期」选择更早一周的任意一天即可回看。补录不会改写历史计划或重启当周提醒。</p>
    {groups.map(group => <ReviewGroup business={plan.business_id} ctx={ctx} group={group} key={group.topic_id + group.week_start} metric={group.metric} readOnly={!!day} refresh={refresh} />)}
  </section>
}

interface GroupProps extends EntryProps {
  business: string
  group: MeasurementReview | ClosedReview
  metric: ReviewMetric
  readOnly?: boolean
}

function ReviewGroup({ business, group, metric, readOnly, ctx, refresh }: GroupProps) {
  const { unit } = metric

  if (group.unavailable) {
    return <p className="text-sm">{group.topic} · 暂无法核对，请确认原发布账号已登录。</p>
  }

  const progress = group.pending ? `待核对 ${group.pending} 篇` : '全部已登记'
  const past = 'week_end' in group ? group : undefined

  return <details className="space-y-2">
    <summary className="cursor-pointer text-sm">
      {group.topic} · {group.week_start} 至 {past?.week_end ?? group.today} · 已登记 {group.recorded} 篇 · {'due' in group && !group.due ? `${group.review_on} 起提醒` : progress}
    </summary>
    {past && <p className="text-xs text-muted-foreground">目标版本 {past.revision} · {past.metric.name} · {past.metric.definition} · 观察 {past.metric.window_hours} 小时{unit && ' · ' + unit} · 读数截至 {past.today}</p>}
    {!readOnly && group.batch && <MeasurementBatch batch={group.batch} ctx={ctx} items={group.items} key={group.batch.key}
      metric={metric} refresh={refresh} start={group.week_start} today={group.today} topic={group.topic} topicId={group.topic_id} />}
    {group.items.map(item => <div className="flex flex-wrap items-center gap-2 text-sm" key={item.action_id}>
      <span className="min-w-0 break-words">{item.title}</span>
      <span className="text-xs text-muted-foreground">运营日 {item.day} · {status(item, unit)}</span>
      {past && item.observed_day && item.observed_day > past.week_end &&
        <span className="text-xs text-muted-foreground">跨周采样{item.state !== 'recorded' && ' · ' + item.observed_day}</span>}
      {group.evidence_key && <MeasurementEvidence
        binding={{ key: group.evidence_key, week_start: group.week_start, target_topic: group.topic_id, action_id: item.action_id }}
        ctx={ctx}
        followup={!readOnly && group.batch ? {
          ctx, refresh, batch: group.batch, metric, topic: group.topic, topicId: group.topic_id,
          start: group.week_start, today: group.today, items: [item]
        } : undefined}
        key={group.evidence_key}
        metric={metric}
        path="/operator/weekly-measurements/evidence"
        title={item.title}
      />}
      <Button onClick={() => host.navigate(scopePath('/content?tab=published&record=' + encodeURIComponent(item.action_id),
        { business_id: business, topic_id: group.topic_id }))} size="sm" variant="outline">查看原发布记录</Button>
    </div>)}
  </details>
}
