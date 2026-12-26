import { Button, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { modelRoleLabel } from './overview-activity'
import { runStates } from './overview-ui'
import { outputRows } from './run-outputs'
import type { Family, RunOutput, Snapshot, Step } from './run-receipt-types'
import { recentRunsLink } from './workspace-navigation'
import { scopePath } from './workspace-state'

interface Choice {
  id: string
  day: string
  version: number
  started: string
}
interface Sample extends Choice, Omit<Step, 'stage'> {
  output?: RunOutput | null
  completed: number
  attempts: number
  rate: string | null
  without_usage: number
  output_errors: number
  tokens_each: string | null
  costs_each: Record<string, string> | null
}
interface Change {
  inputs?: 'unknown' | 'same' | 'changed'
  completion_points: string | null
  tokens_each: string | null
  costs_each: Record<string, string> | null
  routes: 'unknown' | 'same' | 'changed'
  flags: string[]
}
interface Comparison {
  scope: Snapshot['scope']
  anchor: string
  stage: string
  family: Family
  choices: Choice[]
  more: boolean
  previous: Sample | null
  current: Sample
  change: Change | null
}

interface Props {
  ctx: PluginContext
  snapshot: Snapshot
  family: Family
  label: string
}

const families: Record<Family, string> = {
  manual: '手动批次',
  scheduled: '定时计划',
  individual: '单独执行',
  quick: '首次快速执行',
  rerun: '计划重跑'
}

const notices: Record<string, string> = {
  output_unknown: '有步骤缺少产出记录',
  inputs_changed: '生产输入不同',
  inputs_unknown: '无法核对生产输入',
  review_changed: '自动审核规则不同',
  not_ready: '有稿件未通过成稿检查',
  scores_missing: '缺少完整的正文或图片评分',
  quality_lower: '审核通过比例或评分下降',
  volume_changed: '每次执行处理的资料数量不同',
  reuse_changed: '每次执行复用或重复的数量不同',
  output_lower: '有效产出减少或资料缺口增加',
  running: '还有任务未结束，完成率尚未确定',
  unresolved: '有暂停、待处理或状态不明的执行',
  no_completion: '有批次没有完成记录，无法计算单次消耗',
  untracked: '部分执行未记录调用，不按零用量处理',
  unconfirmed: '用量回执不完整',
  plan_changed: '计划版本不同',
  overlap: '两个批次的尝试交错，可能有迟到的恢复或重试',
  roles_changed: '模型用途不同',
  more_output_errors: '每次完成对应的输出错误增加',
  unpriced: '费用回执不完整',
  currencies: '计价币种不同'
}

const routes = { unknown: '模型或服务商记录不全', changed: '模型或服务商不同', same: '已核对相同的模型和服务商' }
const pending = '待核对'

function amounts(value: Record<string, string> | null | undefined) {
  return value && Object.keys(value).length
    ? Object.entries(value)
        .map(([unit, v]) => v + ' ' + unit)
        .join('、')
    : pending
}

function count(value: number | null | undefined) {
  return value == null ? pending : value.toLocaleString()
}

function rows(sample: Sample, stage: string) {
  const { usage } = sample
  const prices = amounts(usage?.costs)
  const known = count(usage?.tokens)
  const outputs = outputRows(stage, sample.output)

  if (outputs.length) {
    const info = sample.output
    outputs.unshift(['产出记录覆盖', info ? info.observations + ' / ' + info.expected : '未留存'])
  }

  return [
    ['计划版本', String(sample.version)],
    ['完成率', sample.rate === null ? '执行中' : sample.rate + '%'],
    ['已完成 / 全部执行', sample.completed + ' / ' + sample.attempts],
    ...outputs,
    [
      '各状态',
      Object.entries(sample.states)
        .map(([state, n]) => (runStates[state] || '其他') + ' ' + n)
        .join('、')
    ],
    ['每次完成用量', sample.tokens_each === null ? pending : sample.tokens_each + ' Token'],
    ['每次完成费用', amounts(sample.costs_each)],
    ['已知 Token', known + (usage?.incomplete && known !== pending ? '（部分）' : '')],
    ['已知费用', prices + (usage?.unpriced && prices !== pending ? '（部分）' : '')],
    ['用途', sample.roles.map(item => modelRoleLabel(item.role)).join('、') || '未记录'],
    ['调用次数', count(usage?.requests)],
    ['其中追加', count(usage?.followups)],
    ['不占日常额度', count(usage?.exempt)],
    ['图像生成', count(usage?.images)],
    ['输入 Token', count(usage?.prompt)],
    ['其中缓存读取', count(usage?.cache_read)],
    ['其中缓存写入', count(usage?.cache_write)],
    ['输出 Token', count(usage?.output)],
    ['底层请求 / 报错', usage?.attempts == null ? pending : usage.attempts + ' / ' + usage.errors],
    ['记录的输出错误', String(sample.output_errors)],
    ['未记录调用的执行', String(sample.without_usage)]
  ]
}

function ComparisonTable({ previous, current, stage }: { previous: Sample; current: Sample; stage: string }) {
  const before = rows(previous, stage)

  return (
    <div className="overflow-x-auto rounded-md border">
      <table aria-label="批次完成率和模型消耗" className="w-full table-fixed text-left text-xs tabular-nums">
        <thead className="bg-muted/50 font-medium">
          <tr>
            <th className="w-[32%] p-2">指标</th>
            <th className="p-2" scope="col">
              对照批次
              <br />
              {previous.day}
            </th>
            <th className="p-2" scope="col">
              当前批次
              <br />
              {current.day}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows(current, stage).map(([key, value], i) => (
            <tr className="border-t" key={key}>
              <th className="p-2 font-normal" scope="row">
                {key}
              </th>
              <td className="break-words p-2">{before[i][1]}</td>
              <td className="break-words p-2 text-foreground">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function trend(value: string, up: string, down: string, equal: string, suffix: string) {
  if (value === '0') {
    return equal
  }

  return (value.startsWith('-') ? down + ' ' + value.slice(1) : up + ' ' + value) + suffix
}

function Findings({ change }: { change: Change }) {
  const { completion_points: points, tokens_each: tokens, costs_each: costs } = change
  const reasons = change.flags.filter(code => Object.hasOwn(notices, code)).map(code => notices[code])

  return (
    <div className="space-y-1">
      {points !== null && (
        <p className="font-medium text-foreground">
          {trend(points, '完成率上升', '完成率下降', '完成率相同', ' 个百分点')}
        </p>
      )}
      {tokens !== null && <p>{trend(tokens, '每完成一次多用', '每完成一次少用', '每完成一次用量相同', ' Token')}</p>}
      {costs && (
        <p>
          每次完成费用变化 ·{' '}
          {Object.entries(costs)
            .map(([unit, v]) => trend(v, '多', '少', unit + ' 持平', ' ' + unit))
            .join('、')}
        </p>
      )}
      <p>{[routes[change.routes], ...reasons].join('。')}。</p>
      {change.inputs === 'same' && <p>已核对本步骤保存的生产输入标识一致。</p>}
    </div>
  )
}

function matches(data: Comparison, snapshot: Snapshot, baseline: string) {
  if (
    data?.scope?.business_id !== snapshot.scope.business_id ||
    data.scope.topic_id !== snapshot.scope.topic_id ||
    data.anchor !== snapshot.run.id ||
    data.family !== snapshot.comparison ||
    data.stage !== snapshot.run.stage ||
    data.current?.version !== snapshot.version ||
    data.current.day !== snapshot.day ||
    !Array.isArray(data.choices)
  ) {
    return false
  }

  if (!data.previous) {
    return !baseline && !data.change && !data.choices.length
  }

  const choice = data.choices.find(item => item.id === (baseline || data.choices[0]?.id))

  return Boolean(
    choice &&
    data.change &&
    data.previous.id === choice.id &&
    data.previous.day === choice.day &&
    data.previous.version === choice.version &&
    data.previous.id !== data.current.id
  )
}

interface View {
  snapshot: Snapshot
  data: Comparison
  pages: string[]
}

export function RunComparison({ ctx, snapshot, family, label }: Props) {
  const [view, setView] = useState<View>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pendingRequest = useRef<AbortController | null>(null)
  const data = view?.snapshot === snapshot ? view.data : undefined
  const pages = data && view ? view.pages : []

  useEffect(() => {
    setBusy(false)
    setError('')

    return () => pendingRequest.current?.abort()
  }, [ctx, snapshot])

  async function read(baseline = '', history: string[] = []) {
    if (busy) {
      return
    }

    const controller = new AbortController()
    pendingRequest.current = controller
    setBusy(true)
    setError('')
    const params = new URLSearchParams()

    if (baseline) {
      params.set('baseline', baseline)
    }

    const before = history.at(-1)

    if (before) {
      params.set('before', before)
    }

    try {
      const path = '/runs/' + encodeURIComponent(snapshot.run.id) + '/comparison?' + params
      const value = await ctx.rest<Comparison>(scopePath(path, snapshot.scope))

      if (controller.signal.aborted) {
        return
      }

      if (!matches(value, snapshot, baseline)) {
        setView(undefined)
        setError('对照记录与当前任务或所选批次不符，请重新核对。')

        return
      }

      setView({ data: value, pages: history, snapshot })
    } catch {
      if (!controller.signal.aborted) {
        setView(undefined)
        setError('未能获取同类批次，请重新核对。')
      }
    } finally {
      if (!controller.signal.aborted) {
        setBusy(false)
      }
    }
  }

  const previous = data?.previous
  const last = data?.choices.at(-1)

  return (
    <section aria-label={label + '批次对比'} className="space-y-2 border-t pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy} onClick={() => void read(previous?.id, pages)} size="sm" variant="outline">
          {busy ? '核对中…' : data ? '刷新批次对比' : '比较同类批次'}
        </Button>
        {data && (
          <Button disabled={busy} onClick={() => setView(undefined)} size="sm" variant="ghost">
            收起对比
          </Button>
        )}
      </div>
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      {data && (
        <>
          <p className="font-medium text-foreground">
            {label} · {families[family]} · 当前批次从 {formatTimestamp(data.current.started)} 开始
          </p>
          {!previous && <p>当前主题没有更早的同类批次。</p>}
          {previous && data.change && (
            <>
              <label className="flex flex-wrap items-center gap-2">
                选择对照批次
                <select
                  aria-label="选择对照批次"
                  className="min-w-0 max-w-full rounded-md border bg-background p-1.5 text-foreground"
                  disabled={busy}
                  onChange={e => void read(e.target.value, pages)}
                  value={previous.id}
                >
                  {data.choices.map((item, index) => (
                    <option key={item.id} value={item.id}>
                      {index + 1} · {formatTimestamp(item.started)} · 版本 {item.version}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex flex-wrap gap-1">
                {pages.length > 0 && (
                  <Button disabled={busy} onClick={() => void read('', pages.slice(0, -1))} size="sm" variant="link">
                    较新批次
                  </Button>
                )}
                {last && data.more && (
                  <Button disabled={busy} onClick={() => void read('', [...pages, last.id])} size="sm" variant="link">
                    更早批次
                  </Button>
                )}
                <Button
                  disabled={busy}
                  onClick={() => host.navigate(recentRunsLink(snapshot.scope, previous.id))}
                  size="sm"
                  variant="link"
                >
                  查看对照记录
                </Button>
              </div>
              <Findings change={data.change} />
              <ComparisonTable current={data.current} previous={previous} stage={data.stage} />
              {(previous.output || data.current.output) && (
                <p>产出按每次执行结束时的记录合计。多次执行可能涉及同一份资料或稿件，评分仅在该批记录完整时显示。</p>
              )}
              <p>
                只比较当前步骤。完成率按全部执行记录计算，包括重试、跳过、暂停和取消。每次完成的消耗含失败尝试。缓存已计入输入。
              </p>
              <p>
                差额只描述本地回执。生产输入标识和自动评分不能完整证明内容质量相同，单价版本也未核实，请另核对实际账单。
              </p>
            </>
          )}
        </>
      )}
    </section>
  )
}
