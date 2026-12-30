import { type LoginDiagnostic, safeLoginDiagnostic } from '@hermes/plugin-sdk'

import type { LoginObservation } from './login-state'
import type { BrowserCommand, Guest } from './types'

type Fields = Partial<LoginDiagnostic>
const active = new WeakMap<Guest, LoginDiagnostics>()

interface WorkerDiagnosticContext {
  active: () => boolean
  identity: () => Promise<Fields>
}

const contexts = new WeakMap<Guest, WorkerDiagnosticContext>()

export function bindLoginContext(guest: Guest, context: WorkerDiagnosticContext) {
  contexts.set(guest, context)

  return () => { contexts.delete(guest) }
}

function commandFields(cmd?: BrowserCommand) {
  return { command: cmd?.kind, command_id: cmd?.id, run_id: cmd?.payload.run_id, batch_id: cmd?.payload.manual_run_id }
}

function reportWriteFailure() {
  if (!writeFailureReported) {
    writeFailureReported = true
    console.warn('登录诊断写入失败，请检查应用日志目录权限。')
  }
}

function record(data: LoginDiagnostic, context?: WorkerDiagnosticContext) {
  const bridge = typeof window !== 'undefined' && window.hermesDesktop?.loginDiagnostics

  if (!bridge) { return }
  const snapshot = { ...data, window_visible: document.visibilityState === 'visible', active_owner: context?.active() }
  const send = (identity: Fields) => bridge.record(safeLoginDiagnostic({ ...snapshot, ...identity }))
  // Snapshot the active route before hashing. Diagnostics must never delay a command.
  void (context ? context.identity().then(send) : send({})).catch(reportWriteFailure)
}

export function recordWorkerState(event: 'WORKER_STARTED' | 'WORKER_STOPPED' | 'WORKER_ACTIVE_CHANGED',
  context: WorkerDiagnosticContext) {
  record({ event, source: 'worker' }, context)
}

export function diagnosticPlatform(command: BrowserCommand) {
  if (command.kind === 'site_publish' || command.payload.readonly_inventory === 'site_editor' || command.payload.readonly_inventory === 'site_notifications' || command.payload.source === 'site_reply') {return String(command.payload.platform)}

  if (command.payload.readonly_inventory === 'weibo_notifications') { return 'weibo' }

  return command.payload.readonly_inventory === 'zhihu_notifications' || command.payload.platform === 'zhihu'
    ? 'zhihu' : 'xiaohongshu'
}

export function recordWorkerCommand(event: 'WORKER_CLAIM' | 'WORKER_EXECUTE', guest: Guest, command: BrowserCommand) {
  const platform = diagnosticPlatform(command)

  record({ ...pageInfo(guest), ...commandFields(command), platform, source: 'worker', event }, contexts.get(guest))
}

function pageInfo(guest: Guest): Fields {
  const partition = guest.getAttribute?.('partition')?.match(/^persist:operations-([a-f0-9]{12})/)?.[1]

  const info: Fields = {
    connected: guest.isConnected, partition,
    guest_hidden: Boolean(guest.closest?.('[aria-hidden="true"],[hidden],[inert]'))
  }

  try {
    const url = new URL(guest.getURL())
    info.host = url.hostname
    info.path = url.pathname.match(/^\/(?:user\/profile|explore|notification|notifications|search_result|login|404|publish|creator)(?=\/|$)/)?.[0]
      || (url.pathname === '/' ? '/' : '/other')
    info.guest_id = guest.getWebContentsId?.()
    info.main_frame_loading = guest.isLoadingMainFrame?.()
  } catch {
    // Navigation and guest disposal can both invalidate the webContents handle.
    info.phase = 'detached'
  }

  return info
}

export class LoginDiagnostics {
  private readonly context?: WorkerDiagnosticContext
  private previous?: string
  private signature = ''
  private lastError = ''
  private samples = 0
  private started = Date.now()
  private snapshot: Fields = {}
  private monitorSnapshot: Fields = {}
  private abortSource?: LoginDiagnostic['source']
  private step?: number
  private operation?: string
  private ended = false
  private navigation = 0

  constructor(private guest: Guest, private platform: string, private command?: BrowserCommand) {
    // An unmount can unbind the guest before the last in-flight command aborts.
    this.context = contexts.get(guest)

    if (command) { active.set(guest, this) }
  }

  private emit(event: LoginDiagnostic['event'], fields: Fields = {}) {
    if (this.ended && fields.phase !== 'evidence') { return }
    const task = this.command ? this : active.get(this.guest)
    record({
      ...pageInfo(this.guest), platform: this.platform, source: this.command ? 'task' : 'monitor',
      ...commandFields(task?.command),
      sequence: task?.step, operation: task?.operation, navigation: this.navigation,
      ...fields, event
    }, this.context)
  }

  begin(operation: string) {
    const start = !this.operation
    this.operation = ['account', 'collection', 'ready', 'inventory', 'interaction', 'execution', 'notification-check'].includes(operation)
      ? operation : 'other'

    if (start) { this.emit('LOGIN_CHECK_START') }
  }

  setStep(sequence: number) { this.step = sequence }

  capture(sequence: number, hasScreenshot: boolean) {
    this.emit('LOGIN_PAGE_STATUS', { sequence, phase: 'evidence', has_screenshot: hasScreenshot })
  }

  page(phase: string, networkCode?: number, rendererReason?: string) {
    if (phase === 'start') {
      this.navigation++
      this.operation = undefined
      this.snapshot = {}
      this.signature = ''
      this.lastError = ''
      this.started = Date.now()
      this.samples = 0
    }

    this.emit('LOGIN_PAGE_STATUS', { phase, network_code: networkCode, renderer_reason: rendererReason })
  }

  sample(observation: LoginObservation, confirmed: boolean, negative: { count: number; ms: number }) {
    this.samples++
    const state = observation.state
    const expected = (this.command || active.get(this.guest)?.command)?.payload.account_id
    const dom = observation.diagnostic

    if (dom) { this.lastError = '' }

    const evidence = {
      rule: dom?.rule, selector: dom?.selector, element: dom?.element, keyword: dom?.keyword,
      account_links: dom?.account_links, account_matches: dom?.account_matches, conflict: dom?.conflict,
      visible: dom?.visible, blank: dom?.blank, ready_state: dom?.ready_state, visibility: dom?.visibility,
      state, confirmed, loading: observation.loading === true,
      account_matches_expected: expected && observation.account_id ? expected === observation.account_id : undefined
    }

    const signature = JSON.stringify(evidence)
    const previous = this.previous

    if (state !== previous) {
      this.emit('LOGIN_STATE_CHANGE', { previous_state: previous, state })
      this.previous = state
    }

    this.snapshot = {
      ...evidence, samples: this.samples, negative_samples: negative.count, negative_ms: negative.ms,
      duration_ms: Date.now() - this.started
    }
    const task = active.get(this.guest)

    if (!this.command && task) { task.monitorSnapshot = this.snapshot }

    if (signature !== this.signature) {
      this.signature = signature
      this.emit('LOGIN_DOM_EVIDENCE', this.snapshot)
    }
  }

  error(code: string, cause?: unknown, networkCode?: number) {
    if (code === this.lastError) { return }
    this.lastError = code
    this.emit('LOGIN_CHECK_ERROR', {
      ...this.snapshot, error_code: code, network_code: networkCode,
      error_detail: errorDetail(code, cause), error_type: cause instanceof Error ? cause.name : undefined, duration_ms: Date.now() - this.started
    })
  }

  abort(code: string, dispatch: string, source: 'task' | 'monitor' = 'task') {
    if (this.ended) { return }
    this.abortSource = source

    if (source === 'monitor') { this.snapshot = this.monitorSnapshot }
    this.emit('LOGIN_ABORT', {
      ...this.snapshot, source, error_code: code, dispatch_state: dispatch, duration_ms: Date.now() - this.started
    })
    this.ended = true
  }

  evidence() {
    if (!this.snapshot.state) { return undefined }

    return safeLoginDiagnostic({ ...this.snapshot, event: 'LOGIN_DOM_EVIDENCE', source: this.abortSource || 'task' })
  }

  finish() {
    this.ended = true

    if (active.get(this.guest) === this) { active.delete(this.guest) }
  }
}

// Errors from guest scripts may contain DOM text, query strings or credentials.
function errorDetail(code: string, cause: unknown) {
  if (code === 'OBSERVE_FAILED') { return 'sync_failed' }

  if (code === 'RENDERER_GONE') { return 'renderer_crashed' }

  if (code === 'LOGIN_TIMEOUT') { return 'page_not_ready' }

  if (code === 'SCRIPT_TIMEOUT') { return cause ? 'observer_timeout' : 'script_timeout' }

  if (code === 'NAVIGATION_FAILED') { return 'navigation_interrupted' }
  const message = cause instanceof Error ? cause.message : ''

  if (/destroyed|detached|must be attached|not attached/i.test(message)) { return 'guest_detached' }

  if (message.includes('已离开任务目标平台')) { return 'invalid_origin' }

  return 'script_rejected'
}

let writeFailureReported = false
