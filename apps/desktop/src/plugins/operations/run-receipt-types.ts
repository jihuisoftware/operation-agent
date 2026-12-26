import type { AgentTurn } from './agent-turns'
import type { ModelUsage } from './overview-activity'
import type { OperationScope } from './workspace-state'

export type Family = 'manual' | 'scheduled' | 'individual' | 'quick' | 'rerun'

export interface Totals extends ModelUsage {
  requests: number
  followups: number
  exempt: number
  pending: number
  images: number
  missing_details: boolean
}

export interface Role extends Totals {
  role: string
}

export interface Step {
  stage: string
  states: Record<string, number>
  roles: Role[]
  usage: Totals | null
}

export interface Snapshot {
  comparison?: Family | null
  scope: OperationScope
  day: string
  version: number
  group: 'manual' | 'scheduled' | 'single'
  run: Step & { id: string; state: string; turns?: AgentTurn[]; missing_turns?: number }
  stages: Step[]
  total: Totals | null
}
