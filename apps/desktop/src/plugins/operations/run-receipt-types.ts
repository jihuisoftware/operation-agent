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

export interface RunOutput {
  observations: number
  expected: number
  counts: Record<string, number>
  scores: { text?: string; visual?: string }
}

export interface DraftAttempts {
  limit: number
  reserved: number
  sites: number
  suggested: number
  question: number
  pending: number
  incomplete: number
}

export interface Snapshot {
  comparison?: Family | null
  scope: OperationScope
  day: string
  version: number
  group: 'manual' | 'scheduled' | 'single'
  run: Step & {
    id: string
    state: string
    turns?: AgentTurn[]
    missing_turns?: number
    output?: RunOutput | null
    inbox_drafts?: DraftAttempts
  }
  stages: Step[]
  total: Totals | null
}
