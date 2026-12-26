import { Button, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { ChoiceField } from './configuration-choices'

export interface RequestGuard {
  revision: number
  limit: number | null
}

interface Props {
  ctx: PluginContext
  guard: RequestGuard
  disabled: boolean
  save: (guard: RequestGuard) => void
  pending: (busy: boolean) => void
}

const modes = [
  {value: 'default', label: '不限次数（默认）'},
  {value: 'limited', label: '限制每轮请求次数'},
  {value: 'regular', label: '仅常规采集'}
]

function modeFor(limit: number | null) {
  if (limit === null) { return 'default' }

  return limit === 0 ? 'regular' : 'limited'
}

function describe(limit: number | null) {
  if (limit === null) { return '不限次数' }

  return limit === 0 ? '仅常规采集' : `每轮最多 ${limit} 次`
}

export function CollectionRequestGuard({ ctx, guard, disabled, save, pending }: Props) {
  const [mode, setMode] = useState(() => modeFor(guard.limit))
  const [amount, setAmount] = useState(String(guard.limit || 3))
  const [error, setError] = useState(false)
  const [notice, setNotice] = useState('')
  const limit = mode === 'default' ? null : mode === 'regular' ? 0 : Number(amount)
  const invalid = mode === 'limited' && (!/^\d+$/.test(amount) || Number(amount) < 2 || Number(amount) > 100)

  async function submit() {
    if (error || disabled || invalid || limit === guard.limit) { return }
    pending(true)
    setNotice('')

    try {
      const result = await ctx.rest<RequestGuard>('/collection-budget/model-requests', {
        method: 'PUT', body: { revision: guard.revision, limit }
      })

      if (result.revision !== guard.revision + 1 || result.limit !== limit) {
        setError(true)

        return
      }

      save(result)
      setNotice('已保存采集模型设置，' + describe(limit) + '。')
    } catch {
      setError(true)
    } finally {
      pending(false)
    }
  }

  return <section aria-label="采集模型请求保护" className="space-y-2 border-t pt-4">
    <fieldset className="space-y-3" disabled={disabled || error}>
      <ChoiceField allowCustom={false} allowEmpty={false} label="单轮采集模型请求" onChange={next => { setMode(next); setNotice('') }}
        options={modes} value={mode} />
      {mode === 'limited' && <label className="block space-y-1 text-sm">
        每轮最多请求次数
        <Input aria-invalid={invalid} max={100} min={2} onChange={e => { setAmount(e.target.value); setNotice('') }}
          step={1} type="number" value={amount} />
      </label>}
      {invalid && <p role="alert">请输入 2 至 100 的整数，至少留一次检索和一次评分。</p>}
      <p className="text-xs text-muted-foreground">只限制当前主题的信息采集模型。最后一次请求用于评分。仅常规采集时不请求模型，仍可复用已有计划。网页读取另受每日上限约束。</p>
      <p className="text-xs text-muted-foreground">采集模型不占日常额度，仍可能收费。调低上限会在下次请求前检查，已发出的请求无法撤回。提高或取消上限从下一轮生效。</p>
      <Button disabled={disabled || error || invalid || limit === guard.limit} onClick={() => void submit()} variant="outline">保存请求设置</Button>
    </fieldset>
    {error && <p role="alert">请求设置未确认，请点「重新读取」核对当前设置。</p>}
    {notice && <p role="status">{notice}</p>}
  </section>
}
