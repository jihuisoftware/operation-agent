import { Button } from '@hermes/plugin-sdk'

import type { StyleValues } from './use-writing-preferences'

type Field = Exclude<keyof StyleValues, 'scene'>

export interface Adoption {
  scene: string
  stamp?: string
  before: Partial<Record<Field, string>>
}

interface Proposal {
  values: StyleValues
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

  return { scene: current?.scene ?? values.scene, stamp: current?.stamp ?? proposal?.recommendation_stamp, before }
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
  values: StyleValues
  labels: Record<Field, string>
  edit: (next: StyleValues) => void
}

export function AdoptedPreferences({ adoption, values, labels, edit }: Props) {
  return <section aria-label="待保存的推荐" className="space-y-2 border-l-2 border-primary/50 pl-3 text-sm">
    <p className="font-medium">已采纳，待保存 · {adoption.scene}</p>
    <p className="text-xs text-muted-foreground">撤销会将该项还原到采纳前，保留其他项目的修改。</p>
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
  </section>
}
