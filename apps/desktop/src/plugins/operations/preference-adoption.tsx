import { Button } from '@hermes/plugin-sdk'

import type { StyleValues } from './use-writing-preferences'

type Field = Exclude<keyof StyleValues, 'scene'>

export interface Adoption {
  scene: string
  stamp?: string
  basis?: Record<string, number>
  before: Partial<Record<Field, string>>
}

interface Proposal {
  values: StyleValues
  basis: Record<string, number>
  recommendation_stamp?: string
}

export const sceneWarning = '已采纳的推荐来自其他写作场景。请切回原场景或撤销采纳后再继续。'

function changedKeys(values: StyleValues, next: StyleValues) {
  return (Object.keys(next) as (keyof StyleValues)[])
    .filter((key): key is Field => key !== 'scene' && next[key] !== values[key])
}

// Keep the original manual value even when the same field is adopted a second time.
export function trackAdoption(current: Adoption | undefined, saved: StyleValues, values: StyleValues,
  next: StyleValues, proposal?: Proposal): Adoption | undefined {
  if (next === saved) { return }
  const before = { ...current?.before }

  for (const key of changedKeys(values, next)) {
    if (next[key].trim() === saved[key] || next[key] === before[key]) {
      delete before[key]
    } else if (proposal && next[key] === proposal.values[key]) {
      before[key] ??= values[key]
    } else if ((key !== 'notes' && key !== 'avoid') || !next[key].trim()) {
      // Continuing to edit suggested prose still uses it. A new discrete option replaces it.
      delete before[key]
    }
  }

  if (!Object.keys(before).length) { return }

  return { scene: current?.scene ?? values.scene, stamp: current?.stamp ?? proposal?.recommendation_stamp,
    basis: current?.basis ?? proposal?.basis, before }
}

export function adoptionFields(action: string, adoption?: Adoption) {
  if (!adoption) { return action === 'save' ? { recommended:false } : {} }

  if (!['save', 'preview', 'suggest'].includes(action)) { return {} }

  return {
    recommended: true,
    ...(adoption.stamp && { recommendation_stamp:adoption.stamp }),
    ...(adoption.stamp && action === 'save' && { recommended_fields:Object.keys(adoption.before) })
  }
}

interface Props {
  adoption: Adoption
  showBasis?: boolean
  values: StyleValues
  labels: Record<Field, string>
  edit: (next: StyleValues) => void
}

export function RecommendationBasis({ basis, accepted = false }: { basis: Record<string, number>, accepted?: boolean }) {
  return <details className="text-xs text-muted-foreground">
    <summary className="cursor-pointer">{accepted ? '采纳时的推荐依据' : '推荐依据'}</summary>
    <p className="mt-1">
      主题与计划{Object.entries(basis).filter(([, n]) => n > 0).map(([k, n]) => ' · ' + k + ' ' + n + ' 条')}
    </p>
  </details>
}

export function AdoptedPreferences({ adoption, values, labels, edit, showBasis = true }: Props) {
  return <section aria-label="待保存的推荐" className="space-y-2 border-l-2 border-primary/50 pl-3 text-sm">
    <p className="font-medium">已采纳，待保存 · {adoption.scene}</p>
    <p className="text-xs text-muted-foreground">撤销会将该项还原到采纳前，保留其他项目的修改。</p>
    {showBasis && adoption.basis && <RecommendationBasis accepted basis={adoption.basis} />}
    {adoption.scene !== values.scene && <p className="text-destructive" role="alert">{sceneWarning}</p>}
    {(Object.keys(adoption.before) as Field[]).map(key => (
      <div className="flex items-center justify-between gap-2" key={key}>
        <p className="min-w-0 break-words">
          <span className="mr-1 text-xs text-muted-foreground">{labels[key]}</span>
          {values[key] || '清空'}
        </p>
        <Button aria-label={'撤销采纳' + labels[key]} onClick={() => edit({ ...values, [key]: adoption.before[key] })}
          size="sm" variant="ghost">撤销采纳</Button>
      </div>
    ))}
    {Object.keys(adoption.before).length > 1 &&
      <Button onClick={() => edit({ ...values, ...adoption.before })} size="sm" variant="outline">撤销全部采纳</Button>}
  </section>
}
