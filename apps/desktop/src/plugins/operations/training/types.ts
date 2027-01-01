import type { PluginContext, PluginStorage } from '@hermes/plugin-sdk'

import type { EditPair } from '../creative-settings'
import type { DraftObservation } from '../draft-observation'
import type { ScoreOption } from '../use-writing-preferences'

export interface Annotation {
  field: 'title' | 'body'
  start: number
  end: number
  quote: string
  note: string
}
export interface Review {
  score: number
  tags: string[]
  note: string
  dimensions: Record<string, number>
  scope: string
  explicit?: boolean
  annotations: Annotation[]
  learned?: boolean
  summary?: string
  signals?: string[]
  tokens?: number | null
  edit?: string
}
export interface Rule {
  id: string
  basis?: string
  pending_review?: boolean
  state: string
  scene: string
  text: string
  count?: number
  total?: number
  sources: string[]
  earlier?: string[]
}
export interface Version {
  id: string
  parent: string
  kind: string
  at: string
  title: string
  body: string
  review?: Review
  favorite?: boolean
  reference?: boolean
  handoff?: string
  tests?: string[]
  check?: string
  tokens?: number | null
  rules?: Record<string, string>[]
}
export interface ExerciseCard {
  form?: string
  division?: string
  scene: string
  intent: string
  focus: string
  observation: string
  primary_id: string
  asset_id: string
  limit: number
}

export interface Session {
  card?: ExerciseCard
  article?: string
  id: string
  seed: string
  best?: string
  from_version?: string
  mode: string
  scene: string
  versions: Version[]
  links: Record<string, string>
  assets?: string[]
  focus?: string
  updated: number
}
export interface Work {
  id: string
  title: string
  excerpt: string
  revision: string
  scene: string
}
export interface TopicReference {
  card_revision?: string
  brief_id: string
  candidate_index: number
  review: string
}

export interface TrialSource {
  role?: 'inspiration' | 'fact'
  id: string
  title: string
  site?: string
  signature: string
  day: string
  published_at?: string
  excerpt: string
  shortened: boolean
}
export interface Website {
  can_prepare?: boolean
  target?: {topic_id: string; business_id: string; account: string; epoch: number}
  picks?: Record<string,{state:'ready' | 'stale' | 'filled' | 'uncertain' | 'duplicate'; at:string; public_check?:DraftObservation}>
  origin: string
  account_hint: string
  verified: boolean
  version: number
  blocked: boolean
  passes: number
  limits: {title: number; body: number}
  purpose: string
  editor: string
}
export interface Example {
  id: string
  kind: 'file' | 'training' | 'work'
  title: string
  body?: string
  excerpt?: string
  scene: string
  size: number
  enabled: boolean
  revision?: string
  structure_only?: boolean
}
export interface Catalog {
  creative_edits?: EditPair[]
  library?: Example[]
  website?: Website
  platform: string
  platforms: Record<string, string>
  topic: string
  stamp: string
  scope: string
  active: boolean
  sessions: Session[]
  selected: string
  notice: string
  days: number
  paused: boolean
  can_undo: boolean
  works: Work[]
  sources: { id: string; title: string; signature?: string }[]
  selection?: TrialSource[]
  proposal?: { title: string; reference: TopicReference; card?: ExerciseCard }
  materialSet?: string
  image_limit?: number
  images: { id: string; name: string; edition?: string }[]
  topics: { title: string; sources: string[] }[]
  rules: Rule[]
  unavailable_reviews?: string[]
  scenes: string[]
  dimensions: string[]
  tags: ScoreOption[]
  stats: {
    count: number
    versions: number
    tokens: number
    unknown: number
    recent?: number
    changes?: number
    first_count: number
    first?: number
    average?: number
    satisfied?: number
    problems: string[]
  }
}
export type LinkPreview = { site: string; title: string; body: string } | { embedded: string }

export interface Room {
  ctx: PluginContext
  data: Catalog
  busy: string
  pick: (id: string) => void
  run: (action: string, fields?: Record<string, unknown>) => Promise<boolean>
  storage: PluginStorage
  journal: string
  selected: string
  openReview: (id: string) => void
  evidence: (id: string) => Promise<TrialSource[]>
  previewLink: (url: string, embedded?: string) => Promise<LinkPreview>
  readExample: (item: Example) => Promise<{ title: string; body: string }>
}
export const latest = (item: Session) => item.versions[item.versions.length - 1]

export function findVersion(data: Catalog, id: string) {
  for (const item of data.sessions) {
    const row = item.versions.find(v => v.id === id)

    if (row) {
      return { item, row }
    }
  }
}

export const dateLabel = (time: string) =>
  new Date(time).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
