import { Button, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import {DeleteIcon} from './delete-icon'
import { useEffect, useState } from 'react'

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
  outcome?: string
  stale?: boolean
  conflicts?: { id: string; statement: string; status: string }[]
  status: string
  evidence: { title?: string; id?: string; url?: string; name?: string; value?: number }[]
  review_on?: string
  conclusion?: string
  assets: string[]
  trial_task_id?: string
  question_origin?: string
  conditions?: string
  counterexample?: string
  suggested_experiment?: string
  guidance?: 'prefer' | 'avoid' | 'observe'
  observations?: { day: string; value: number; baseline: number; unit: string; definition: string }[]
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
  ctx: PluginContext
  row: Experience
  change: (action: string, fields?: Record<string, string>) => Promise<void>
}

function VisualEvidence({ ctx, assets }: { ctx: PluginContext; assets: string[] }) {
  const [pictures, setPictures] = useState<string[]>([])
  const key = JSON.stringify(assets)
  useEffect(() => {
    let live = true
    const ids: string[] = JSON.parse(key)
    void Promise.all(
      ids.map(async id => {
        try {
          const image = await ctx.rest<{ mime: string; data: string }>(
            '/assets/' + encodeURIComponent(id) + '?thumbnail=true'
          )
          return 'data:' + image.mime + ';base64,' + image.data
        } catch {
          return ''
        }
      })
    ).then(value => {
      if (live) setPictures(value)
    })
    return () => {
      live = false
    }
  }, [ctx, key])
  return (
    <div className="flex flex-wrap gap-3">
      {pictures.map((src, index) => (
        <figure key={assets[index] + index}>
          {src ? (
            <img className="h-44 w-36 object-contain" src={src} alt={'视觉依据 ' + (index + 1)} />
          ) : (
            <p>素材不可用</p>
          )}
          <figcaption>{assets.length === 2 ? ['原版', '选用版'][index] : '第 ' + (index + 1) + ' 张'}</figcaption>
        </figure>
      ))}
    </div>
  )
}

function TrialForm({ row, change }: Pick<EntryProps, 'row' | 'change'>) {
  const [metric, setMetric] = useState(row.experiment?.metric || '有效咨询')
  const [variable, setVariable] = useState(row.experiment?.variable || row.suggested_experiment || row.statement)
  const [control, setControl] = useState('')
  const [direction, setDirection] = useState('higher')
  const [review, setReview] = useState('')
  return (
    <details>
      <summary className="cursor-pointer">今天试一次</summary>
      <div className="grid gap-2 py-2">
        <label>
          本次只改变 <input value={variable} onChange={e => setVariable(e.target.value)} maxLength={800} />
        </label>
        <label>
          比较指标 <input value={metric} onChange={e => setMetric(e.target.value)} maxLength={100} />
        </label>
        <label>
          目标方向{' '}
          <select value={direction} onChange={e => setDirection(e.target.value)}>
            <option value="higher">越高越好</option>
            <option value="lower">越低越好</option>
          </select>
        </label>
        <label>
          对照稿件 ID（可选） <input value={control} onChange={e => setControl(e.target.value)} />
        </label>
        <label>
          复盘日期（默认一周后） <input type="date" value={review} onChange={e => setReview(e.target.value)} />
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

function ExperienceSummary({ row }: Pick<EntryProps, 'row'>) {
  return (
    <>
      <h3 className="font-medium">
        {row.category} · {states[row.status] || row.status} {row.platform} · {formatTimestamp(row.created)}
      </h3>
      {row.question && <p>授权问题　{row.question}</p>}
      {row.question_origin && <p>研究问题　{row.question_origin}</p>}
      <p>{row.statement}</p>
      {row.source_type && (
        <p className="text-sm">
          依据类型 · {row.source_type}
          {row.stale ? ' · 资料较早，检索时已降低权重' : ''}
        </p>
      )}
      {row.conflicts?.map(conflict => (
        <p key={conflict.id} className="text-sm font-medium">
          存在相反建议 · {conflict.statement}（{states[conflict.status]}）请核实适用条件，停用过期条目
        </p>
      ))}
      {row.conditions && <p>适用条件　{row.conditions}</p>}
      {row.counterexample && <p>不同观点　{row.counterexample}</p>}
      {row.suggested_experiment && <p>建议验证　{row.suggested_experiment}</p>}
    </>
  )
}

function ExperienceResults({ row, ctx }: Pick<EntryProps, 'row' | 'ctx'>) {
  return (
    <>
      {row.observations?.map(sample => (
        <p key={sample.day}>
          {sample.day} · {sample.definition} · 试验组 {sample.value}
          {sample.unit}，对照组 {sample.baseline}
          {sample.unit}
        </p>
      ))}
      {row.outcome && <p>试验归类 · {row.outcome}</p>}
      {row.guidance && (
        <p>
          后续计划 ·{' '}
          {{ prefer: '优先小范围复用', avoid: '避免重复，尝试其他方案', observe: '积累下一期样本' }[row.guidance]}
        </p>
      )}
      {!!row.evidence.length && (
        <p className="text-sm text-muted-foreground">
          依据　{row.evidence.map(e => e.title || e.url || (e.name ? e.name + ' ' + e.value : e.id)).join('、')}
        </p>
      )}
      {row.assets.length > 0 && <VisualEvidence ctx={ctx} assets={row.assets} />}
      {row.choice_reason && <p>选用理由　{row.choice_reason}</p>}
      {row.valid_until && <p>有效至 {row.valid_until}</p>}
      {row.experiment && (
        <p>
          试验 · {row.experiment.variable} · 观察{row.experiment.metric} ·{' '}
          {row.trial_task_id ? '已关联任务' : '等待可用任务'}
        </p>
      )}
      {row.comparisons?.map((c, i) => (
        <p key={i}>
          {c.definition} · {c.sample_size} 篇样本
        </p>
      ))}
      {row.review_on && <p>复盘日期 {row.review_on}</p>}
      {row.conclusion && <p>本轮复盘 · {row.conclusion}</p>}
    </>
  )
}

export function ExperienceEntry({ ctx, row, change }: EntryProps) {
  const [versions, setVersions] = useState(row.history)
  const [loading, setLoading] = useState(false)
  const [historyError, setHistoryError] = useState('')
  async function loadHistory() {
    if (loading || versions) return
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
    <article id={'experience-' + row.id} className="space-y-2 border-b py-3">
      <ExperienceSummary row={row} />
      <ExperienceResults row={row} ctx={ctx} />
      <details
        onToggle={event => {
          if (event.currentTarget.open) void loadHistory()
        }}
      >
        <summary className="cursor-pointer">修订与历史版本</summary>
        <div className="grid gap-2 py-2">
          <textarea
            aria-label="修订经验"
            className="rounded border bg-transparent p-2"
            value={text}
            maxLength={row.question ? 500 : 800}
            onChange={e => setText(e.target.value)}
          />
          <label>
            有效至 <input type="date" value={until} onChange={e => setUntil(e.target.value)} />
          </label>
          {row.assets.length > 0 && (
            <label>
              选用理由 <input value={reason} maxLength={400} onChange={e => setReason(e.target.value)} />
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
              <Button variant="link" onClick={() => void loadHistory()}>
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
        <TrialForm row={row} change={change} />
        <Button variant="outline" onClick={() => void change('adopt')}>
          {row.question ? '授权自动答复' : '以后都这样'}
        </Button>
        <Button variant="outline" onClick={() => void change('observe')}>
          继续观察
        </Button>
        <Button variant="ghost" onClick={() => void change('expire')}>
          标为失效
        </Button>
        <DeleteIcon label="删除经验" onClick={() => void change('remove')}/>
      </fieldset>
    </article>
  )
}
