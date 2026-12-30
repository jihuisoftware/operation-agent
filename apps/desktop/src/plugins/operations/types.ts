export interface Policy {
  business_theme?: string
  business_subtype?: string
  schema_version: number
  modules: Record<string, boolean>
  manual_confirmation?: boolean
  enabled: boolean
  paused: boolean
  topic: string
  audience: string
  goal: string
  publish_method?: 'normal' | 'hybrid' | 'computer_use'
  web_visual_fallback?: boolean
  web_visual_controls?: boolean
  image_mode?: 'magazine' | 'basic' | 'designer'
  designer_style?: string
  designer_daily_limit?: number
  style: string
  brand: string
  account_id: string
  work_start?: string
  work_end?: string
  draft_goal?: number
  inbox_interval?: number
  timezone: string
  sources: string[]
  rss_sources: string[]
  keywords: string[]
  knowledge: string[]
  follow_terms: string[]
  inbox_drafts?: string[]
  web_distribution?: boolean
  scheduled_inboxes?: Record<string, string>
  notification_platforms?: ('xiaohongshu' | 'zhihu' | 'weibo')[]
  receive_reactions?: boolean
  receive?: { reply: boolean; dm: boolean; follow?: boolean } | null
  allowed: Record<string, boolean>
  limits: Record<string, number>
  times: Record<string, string[]>
  deadline: string
  priority: number
  model_calls: number
  model_budget_mode?: 'calls' | 'tokens'
  model_tokens?: number | null
}

export interface RecordRow {
  id: string
  action_revision?: string
  [key: string]: unknown
}
export interface StageRun extends RecordRow {
  stage: string
  state: string
  detail: string
  started: string
  ended: string | null
}

export interface OperationsState {
  run_epoch?: number | null
  execution_block?: { error_code: string; error: string; cause_at?: number } | null
  web_held?: boolean
  version: number
  policy: Policy
  online: boolean
  runs: RecordRow[]
  actions: RecordRow[]
  events: RecordRow[]
  source: RecordRow[]
  asset: RecordRow[]
  content: RecordRow[]
  metric: RecordRow[]
  report: RecordRow[]
  task: RecordRow[]
  inbox: RecordRow[]
  brief: RecordRow[]
  block: RecordRow[]
}

export interface ReadEndpoint {
  write_protocol?: number
  id: string
  generation: number
  ready: boolean
}

export interface ReadAttempt {
  id: string
  endpoint_id: string
  generation: number
}

export interface WriteAttempt extends ReadAttempt {
  fence: number
}

export interface BrowserCommand {
  web_method?: 'hybrid'
  comment_protocol?: 1
  write_attempt?: WriteAttempt
  read_attempt?: ReadAttempt
  id: string
  intent?: string
  kind: 'account' | 'inbox' | 'publish' | 'interact' | 'verify' | 'message_review' | 'site_publish'
  payload: Record<string, any>
  expires: number
}

export interface Guest extends HTMLElement {
  getZoomFactor: () => number
  sendInputEvent: (event: { type: 'mouseMove' | 'mouseDown' | 'mouseUp'; x: number; y: number; button?: 'left'; clickCount?: number }) => Promise<void>
  getWebContentsId?: () => number
  capturePage?: () => Promise<{ resize: (options: { width: number }) => { toDataURL: () => string } }>
  executeJavaScript: (code: string) => Promise<any>
  loadURL: (url: string) => Promise<void>
  canGoBack: () => boolean
  goBack: () => void
  stop?: () => void
  isLoadingMainFrame?: () => boolean
  getURL: () => string
}

export type Api = <T>(path: string, body?: unknown, method?: string) => Promise<T>
