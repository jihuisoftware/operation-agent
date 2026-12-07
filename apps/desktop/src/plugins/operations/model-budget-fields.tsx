import { Input } from '@hermes/plugin-sdk'
import { useRef } from 'react'

export const TOKENS_PER_MILLION = 1_000_000

export interface ModelBudget {
  tokens: number | null
}

interface Props {
  value: number | null
  onChange: (tokens: number | null) => void
  shared?: boolean
}

export function ModelBudgetFields({ value, onChange, shared = false }: Props) {
  const label = shared ? '全部主题共享' : '当前主题'
  const previousLimit = useRef((shared ? 20 : 10) * TOKENS_PER_MILLION)

  return <fieldset className="space-y-3">
    <legend className="font-medium">{label}的每日模型预算</legend>
    <label className="grid gap-2">{label}每日上限（百万 Token）
      <Input disabled={value === null} max={1000} min={0} onChange={event => {
        const millions = event.target.valueAsNumber
        onChange(Number.isFinite(millions) ? Math.round(millions * TOKENS_PER_MILLION) : 0)
      }} step={1} type="number" value={value === null ? '' : value / TOKENS_PER_MILLION} />
    </label>
    <label className="flex items-center gap-2">
      <input checked={value === null} onChange={event => {
        if (event.target.checked && value !== null) { previousLimit.current = value }
        onChange(event.target.checked ? null : previousLimit.current)
      }} type="checkbox" />不限 Token
    </label>
  </fieldset>
}
