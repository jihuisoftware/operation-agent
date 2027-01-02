import { Badge, Button, formatTimestamp, formatTimestampMinute, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { AssetImage } from './asset-image'
import { BasisSummary, type ComparisonBasis, DailyComparison } from './daily-comparison'
import { DeleteIcon } from './delete-icon'
import { type SampleRange, TrialTimes } from './metric-samples'
import { type ChangeApplication, TrialWork, type TrialWorkSummary } from './trial-work'

interface TrialObservation {
  day: string
  value: number
  baseline: number
  unit: string
  definition: string
  window_hours?: number
  samples?: number[]
  missing?: number
  account_id?: string
  platform?: string
  sample_times?: SampleRange | null
  superseded?: boolean
}

export interface Experience {
  id: string
  topic_id: string
  revision: number
  created: string
  category: string
  question?: string
  valid_until?: string
  platform: string
  choice_reason?: string
  statement: string
  source_type?: string
  daily_comparison?: ComparisonBasis
  unverified_metric?: boolean
  writing_account?: 'matched' | 'unconfirmed'
  metric_change?: string
  outcome?: string
  stale?: boolean
  conflicts?: { id: string; statement: string; status: string }[]
  status: string
  evidence: {
    title?: string
    id?: string
    url?: string
    name?: string
    value?: number
    day?: string
    unit?: string
    definition?: string
    window_hours?: number
    account_id?: string
  }[]
  review_on?: string
  conclusion?: string
  assets: string[]
  trial_task_id?: string
  trial_work?: TrialWorkSummary
  trial_state?: 'waiting' | 'assigned' | 'locked'
  trial_target?: string
  trial_mismatch?: boolean
  question_origin?: string
  conditions?: string
  counterexample?: string
  suggested_experiment?: string
  guidance?: 'prefer' | 'avoid' | 'observe'
  observations?: TrialObservation[]
  experiment?: { metric: string; variable: string; control: string; start: string }
  comparisons?: { definition: string; unit?: string; sample_size: number }[]
  history?: {
    revision: number
    at: string
    statement: string
    status: string
    conclusion?: string
    choice_reason?: string
  }[]
}

const states: Record<string, string> = { adopted: '已采用', observing: '观察中', expired: '已失效' }
interface EntryProps {
  changeApplication?: ChangeApplication
  ctx: PluginContext
  row: Experience
  change: (action: string, fields?: Record<string, string>) => Promise<void>
}

function VisualEvidence({ ctx, assets }: { ctx: PluginContext; assets: string[] }) {
  return (
    <div className="flex flex-wrap gap-3">
      {assets.map((id, index) => (
        <figure key={id + index}>
          <AssetImage alt={'视觉依据 ' + (index + 1)} className="h-44 w-36 object-contain" ctx={ctx} id={id} thumbnail />
          <figcaption>{assets.length === 2 ? ['原版', '选用版'][index] : '第 ' + (index + 1) + ' 张'}</figcaption>
        </figure>
      ))}
    </div>
  )
}

function TrialAssignment({ row, change }: Pick<EntryProps, 'row' | 'change'>) {
  return <div className="flex flex-wrap items-center gap-2 text-sm">
    {row.trial_target && <span>关联任务 · {row.trial_target}</span>}
    {row.trial_mismatch && <span role="status">任务平台或账号与原经验不符，请核对原安排。</span>}
    {row.trial_state === 'waiting' && row.platform && (
      <span>正在等待同平台的任务。有原试验账号时，任务账号也须一致。</span>
    )}
    {row.trial_state === 'locked' ? (
      <span className="text-muted-foreground">试验已开始或安排已变化，不能撤回原任务。可标为失效，停止后续使用。</span>
    ) : <>
      <span>{row.trial_state === 'assigned' ? '撤回将恢复原任务说明，经验保留为观察中。' : '撤回后停止等待，经验保留为观察中。'}</span>
      <Button onClick={() => void change('cancel_trial')} variant="outline">撤回今天的试验</Button>
    </>}
  </div>
}

function TrialForm({ row, change }: Pick<EntryProps, 'row' | 'change'>) {
  const [metric, setMetric] = useState(row.experiment?.metric || '有效咨询')
  const [variable, setVariable] = useState(row.experiment?.variable || row.suggested_experiment || row.statement)
  const [control, setControl] = useState('')
  const [direction, setDirection] = useState('higher')
  const [review, setReview] = useState('')

  if (row.trial_state) {
    return <TrialAssignment change={change} row={row} />
  }

  return (
    <details>
      <summary className="cursor-pointer">今天试一次</summary>
      <div className="grid gap-2 py-2">
        <p className="text-sm text-muted-foreground">仅关联今天尚未执行、未经人工处理的写稿、试运营或选题任务。没有合适任务时等待，不会改动已确认的安排。</p>
        {row.platform && <p className="text-sm">只安排到同一平台。来自账号试验的经验也须匹配原账号。</p>}
        <label>
          本次只改变 <input maxLength={800} onChange={e => setVariable(e.target.value)} value={variable} />
        </label>
        <label>
          比较指标 <input maxLength={100} onChange={e => setMetric(e.target.value)} value={metric} />
        </label>
        <label>
          目标方向{' '}
          <select onChange={e => setDirection(e.target.value)} value={direction}>
            <option value="higher">越高越好</option>
            <option value="lower">越低越好</option>
          </select>
        </label>
        <label>
          对照稿件 ID（可选） <input onChange={e => setControl(e.target.value)} value={control} />
        </label>
        <label>
          复盘日期（默认一周后） <input onChange={e => setReview(e.target.value)} type="date" value={review} />
        </label>
        <Button
          disabled={!metric.trim() || !variable.trim()}
          onClick={() => void change('trial', { metric, variable, control, direction, review_on: review })}
        >
          加入今天的任务
        </Button>
      </div>
    </details>
  )
}

function canGuideWriting(row: Experience) {
  return !row.unverified_metric && row.writing_account !== 'unconfirmed'
}

function WritingAccount({ row }: Pick<EntryProps, 'row'>) {
  if (row.unverified_metric || !row.writing_account) {return null}

  if (row.writing_account === 'matched') {
    return <p className="text-sm text-muted-foreground">写稿时仅适用于原试验账号，当前账号已匹配。</p>
  }

  return <p className="text-sm" role="status">当前登录身份与原试验账号不一致，或身份尚未确认。保留原决定，写稿和推荐暂不引用。请在「运营平台」核对账号。</p>
}

function ExperienceSummary({ row }: Pick<EntryProps, 'row'>) {
  return (
    <>
      <h3 className="flex flex-wrap items-center gap-2 font-medium">
        {row.category}
        <Badge variant={row.unverified_metric ? 'warn' : row.status === 'adopted' ? 'success' : 'muted'}>{row.unverified_metric ? '暂停使用' : states[row.status] || row.status}</Badge>
        <span className="text-xs font-normal text-muted-foreground">{row.platform}</span>
        <span className="ml-auto text-xs font-normal text-muted-foreground">{formatTimestampMinute(row.created)}</span>
      </h3>
      {row.question && <p>授权问题 · {row.question}</p>}
      {row.question_origin && <p>研究问题 · {row.question_origin}</p>}
      <p>{row.statement}</p>
      <WritingAccount row={row} />
      {row.daily_comparison && <BasisSummary basis={row.daily_comparison} />}
      {row.unverified_metric && <p className="text-sm" role="status">{row.metric_change || '原指标依据待核对'}。原决定为「{states[row.status] || row.status}」，当前不用于计划。</p>}
      {row.unverified_metric && row.category === '平台特点' && (
        <p className="text-sm">请在「素材库 → 平台研究」核对试运营样稿的登记信息和读数。下次复盘后，可单独决定是否采用新结论。</p>
      )}
      {row.source_type && (
        <p className="text-sm">
          依据类型 · {row.source_type}
          {row.stale ? ' · 资料较早，检索时已降低权重' : ''}
        </p>
      )}
      {row.conflicts?.map(conflict => (
        <p className="text-sm font-medium" key={conflict.id}>
          存在相反建议 · {conflict.statement}（{states[conflict.status]}）请核实适用条件，停用过期条目
        </p>
      ))}
      {row.conditions && <p>适用条件 · {row.conditions}</p>}
      {row.counterexample && <p>不同观点 · {row.counterexample}</p>}
      {row.suggested_experiment && <p>建议验证 · {row.suggested_experiment}</p>}
    </>
  )
}

function hasResults(row: Experience) {
  return Boolean(row.observations?.length || row.assets.length || row.evidence.length || row.experiment || row.outcome ||
    row.comparisons?.length || row.valid_until || row.review_on || row.conclusion || row.choice_reason || row.guidance)
}

function evidenceLabel(item: Experience['evidence'][number], platform: boolean) {
  if (platform && item.name && item.value != null) {
    return [item.day, item.account_id, `${item.name} ${item.value}${item.unit || ''}`, item.definition,
      item.window_hours && `观察 ${item.window_hours} 小时`].filter(Boolean).join(' · ')
  }

  return item.title || item.url || (item.name ? item.name + ' ' + item.value : item.id)
}

function hasPendingWork(row: Experience) {
  return row.trial_work && row.trial_work.state !== 'applied'
}

function conclusionLabel(row: Experience, revised?: boolean) {
  if (hasPendingWork(row)) {return '原复盘（暂不用于改排）'}

  return revised || row.unverified_metric ? '原复盘（指标已更新）' : '本轮复盘'
}

function ExperienceResults({ row, ctx }: Pick<EntryProps, 'row' | 'ctx'>) {
  const revised = row.observations?.slice(-2).some(sample => sample.superseded)

  if (!hasResults(row)) {return null}

  return (
    <details className="space-y-2 text-sm">
      <summary className="cursor-pointer text-xs text-muted-foreground">依据与结果</summary>
      {row.observations?.map(sample => (
        <p key={sample.day}>
          复盘于 {sample.day} · {sample.platform} {sample.account_id} · {sample.definition} · {sample.window_hours ? `观察 ${sample.window_hours} 小时` : '观察时长未记录'} · 试验组 {sample.value}
          {sample.unit}，对照组 {sample.baseline}
          {sample.unit}
          {sample.samples && ` · 试验 / 对照 ${sample.samples.join(' / ')} 篇`}
          {sample.missing !== undefined && ` · 缺失 ${sample.missing} 篇`}
          {sample.superseded && <strong> · 指标依据已变化，本期不再用于改排</strong>}
          <span className="block text-xs text-muted-foreground"><TrialTimes times={sample.sample_times} /></span>
        </p>
      ))}
      {row.outcome && <p>试验归类 · {row.outcome}</p>}
      {row.guidance && canGuideWriting(row) && !hasPendingWork(row) && (
        <p>
          后续计划 ·{' '}
          {{ prefer: '优先小范围复用', avoid: '避免重复，尝试其他方案', observe: '积累下一期样本' }[row.guidance]}
        </p>
      )}
      {!!row.evidence.length && (
        <p className="text-sm text-muted-foreground">
          {row.unverified_metric ? '原依据' : '依据'} · {row.evidence.map(e => evidenceLabel(e, row.category === '平台特点')).join('、')}
        </p>
      )}
      {row.assets.length > 0 && <VisualEvidence assets={row.assets} ctx={ctx} />}
      {row.choice_reason && <p>选用理由 · {row.choice_reason}</p>}
      {row.valid_until && <p>有效至 {row.valid_until}</p>}
      {row.experiment && (
        <p>
          {row.unverified_metric ? '原试验' : '试验'} · {row.experiment.variable} · 观察{row.experiment.metric}
          {!row.unverified_metric && (row.trial_task_id ? ' · 已关联任务' : ' · 等待可用任务')}
        </p>
      )}
      {row.comparisons?.map((c, i) => (
        <p key={i}>
          {c.definition} · {c.sample_size} 篇样本
        </p>
      ))}
      {row.review_on && !row.unverified_metric && <p>复盘日期 {row.review_on}</p>}
      {row.conclusion && <p>{conclusionLabel(row, revised)} · {row.conclusion}</p>}
    </details>
  )
}

export function ExperienceEntry({ ctx, row, change, changeApplication }: EntryProps) {
  const [versions, setVersions] = useState(row.history)
  const [loading, setLoading] = useState(false)
  const [historyError, setHistoryError] = useState('')

  async function loadHistory() {
    if (loading || versions) {return}
    setLoading(true)

    try {
      setVersions(
        await ctx.rest<NonNullable<Experience['history']>>(
          '/operator/experiences/' + encodeURIComponent(row.id) + '/history'
        )
      )
      setHistoryError('')
    } catch (error) {
      setHistoryError(String(error))
    } finally {
      setLoading(false)
    }
  }

  const [text, setText] = useState(row.statement)
  const [until, setUntil] = useState(row.valid_until || '')
  const [reason, setReason] = useState(row.choice_reason || '')
  const dirty = text !== row.statement || until !== (row.valid_until || '') || reason !== (row.choice_reason || '')

  return (
    <article className="space-y-2 border-b py-3" id={'experience-' + row.id}>
      <ExperienceSummary row={row} />
      <TrialWork change={changeApplication} ctx={ctx} dirty={dirty} key={row.trial_work?.version} row={row} />
      <ExperienceResults ctx={ctx} row={row} />
      <details
        onToggle={event => {
          if (event.currentTarget.open) {void loadHistory()}
        }}
      >
        <summary className="cursor-pointer text-xs text-muted-foreground">修订与历史版本</summary>
        <div className="grid gap-2 py-2">
          <textarea
            aria-label="修订经验"
            className="rounded border bg-transparent p-2"
            maxLength={row.question ? 500 : 800}
            onChange={e => setText(e.target.value)}
            value={text}
          />
          <label>
            有效至 <input onChange={e => setUntil(e.target.value)} type="date" value={until} />
          </label>
          {row.assets.length > 0 && (
            <label>
              选用理由 <input maxLength={400} onChange={e => setReason(e.target.value)} value={reason} />
            </label>
          )}
          <Button
            disabled={!dirty || !text.trim()}
            onClick={() => void change('edit', { statement: text, valid_until: until, choice_reason: reason })}
          >
            保存修订
          </Button>
          {loading && <p role="status">正在读取历史版本…</p>}
          {historyError && (
            <p role="alert">
              {historyError}
              <Button onClick={() => void loadHistory()} variant="link">
                重试
              </Button>
            </p>
          )}
          {versions?.map(h => (
            <p key={h.revision}>
              {formatTimestamp(h.at)} · {states[h.status]} · {h.statement} {h.conclusion} {h.choice_reason}
            </p>
          ))}
        </div>
      </details>
      <fieldset className="flex flex-wrap items-center gap-2" disabled={dirty}>
        {row.category === '内容实验' && row.metric_change && !row.trial_state && row.status !== 'expired' && <DailyComparison change={change} ctx={ctx} row={row} />}
        {(canGuideWriting(row) || row.trial_state) && <TrialForm change={change} row={row} />}
        {!row.unverified_metric && <><Button onClick={() => void change('adopt')} variant="outline">
          {row.question ? '授权自动答复' : '以后都这样'}
        </Button>
        <Button onClick={() => void change('observe')} variant="outline">
          继续观察
        </Button></>}
        <Button onClick={() => void change('expire')} variant="ghost">
          标为失效
        </Button>
        <DeleteIcon label="删除经验" onClick={() => void change('remove')}/>
      </fieldset>
    </article>
  )
}
