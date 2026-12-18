/** Only categorical evidence crosses the diagnostic boundary. Never store arbitrary guest text. */
const states = ['logged_in', 'logged_out', 'verification', 'unknown'] as const

const fields = {
  event: ['LOGIN_CHECK_START', 'LOGIN_DOM_EVIDENCE', 'LOGIN_STATE_CHANGE', 'LOGIN_PAGE_STATUS',
    'LOGIN_CHECK_ERROR', 'LOGIN_ABORT', 'WORKER_STARTED', 'WORKER_STOPPED', 'WORKER_ACTIVE_CHANGED',
    'WORKER_CLAIM', 'WORKER_EXECUTE'],
  source: ['task', 'monitor', 'worker'],
  connection: ['unset', 'local', 'named'],
  profile: ['unset', 'default', 'named'],
  platform: ['xiaohongshu', 'zhihu', 'weibo', 'wechat', 'bilibili', 'douyin'],
  state: states,
  previous_state: states,
  rule: ['challenge', 'login_panel', 'login_button', 'expired_page', 'account_link', 'multiple_accounts',
    'account_menu', 'no_identity', 'loading', 'unsupported_page'],
  selector: ['dialog', 'login-container', 'login-panel', 'Login', 'SignFlow', 'login__type__container',
    'header', 'nav', 'side-bar', 'captcha', 'verify', 'body'],
  element: ['BUTTON', 'A', 'DIV', 'SECTION', 'SPAN', 'FORM', 'MAIN', 'ASIDE', 'HEADER', 'NAV', 'OTHER'],
  keyword: ['扫码登录', '手机登录', '密码登录', '登录后', '请先登录', '登录注册', '账号登录', '登录', '登录/注册', '立即登录',
    '登录状态异常', '登录已过期', '请重新登录', '登录失效', '安全验证', '安全检查', '拖动滑块', '验证码验证', '请…验证'],
  ready_state: ['loading', 'interactive', 'complete'],
  visibility: ['visible', 'hidden', 'prerender'],
  host: ['www.xiaohongshu.com', 'creator.xiaohongshu.com', 'www.zhihu.com', 'weibo.com', 'www.weibo.com', 'www.bilibili.com',
    'passport.bilibili.com', 'mp.weixin.qq.com', 'www.douyin.com'],
  path: ['/', '/explore', '/notification', '/notifications', '/search_result', '/login', '/404',
    '/user/profile', '/publish', '/creator', '/other'],
  phase: ['start', 'dom_ready', 'loaded', 'in_page', 'load_failed', 'renderer_gone', 'redirect', 'detached', 'evidence'],
  command: ['account', 'verify', 'publish', 'interact', 'inbox', 'message_review'],
  operation: ['account', 'collection', 'ready', 'inventory', 'interaction', 'execution', 'notification-check', 'other'],
  error_code: ['AUTH_REQUIRED', 'VERIFICATION_REQUIRED', 'ACCOUNT_CHANGED', 'BROWSER_UNAVAILABLE',
    'COMMAND_EXPIRED', 'LOGIN_TIMEOUT', 'SCRIPT_TIMEOUT', 'SCRIPT_ERROR', 'OBSERVE_FAILED',
    'PAGE_UNAVAILABLE', 'RENDERER_GONE', 'NAVIGATION_FAILED', 'STALE_PAGE'],
  error_detail: ['guest_detached', 'script_rejected', 'script_timeout', 'observer_timeout', 'invalid_origin',
    'navigation_interrupted', 'page_not_ready', 'sync_failed', 'renderer_crashed'],
  error_type: ['TypeError', 'SyntaxError', 'ReferenceError', 'RangeError', 'AbortError', 'SecurityError',
    'TimeoutError', 'Error', 'BrowserExecutionError', 'BrowserReadinessError'],
  dispatch_state: ['not_started', 'read_only', 'submission_started'],
  renderer_reason: ['clean-exit', 'abnormal-exit', 'killed', 'crashed', 'oom', 'launch-failed',
    'integrity-failure', 'memory-eviction']
} as const

const counts = ['duration_ms', 'negative_ms', 'samples', 'negative_samples', 'account_links',
  'account_matches', 'guest_id', 'sequence', 'network_code', 'navigation'] as const

const flags = ['loading', 'blank', 'conflict', 'visible', 'confirmed', 'connected',
  'account_matches_expected', 'main_frame_loading', 'window_visible', 'guest_hidden', 'has_screenshot', 'active_owner'] as const

const fingerprints = ['partition', 'worker_hash', 'renderer_id', 'profile_hash', 'connection_hash', 'account_hash'] as const
const identifiers = ['command_id', 'run_id', 'batch_id'] as const
export interface LoginDiagnosticApi {
  record: (data: LoginDiagnostic) => Promise<void>
  export: (ids: string[] | 'all') => Promise<{ count: number; filename?: string }>
}

export type LoginDiagnostic = {
  event: typeof fields.event[number]
  source: typeof fields.source[number]
} & Partial<Record<typeof fingerprints[number], string> & Record<typeof counts[number], number> & Record<typeof flags[number], boolean> &
  Record<typeof identifiers[number], string> & Record<Exclude<keyof typeof fields, 'event' | 'source'>, string>>

export function diagnosticId(value: unknown): string | undefined {
  return typeof value === 'string' && /^(?:(?:manual|debug|resume):)?(?:[a-f0-9]{32,64}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/i.test(value) ? value : undefined
}

export function safeLoginDiagnostic(raw: LoginDiagnostic): LoginDiagnostic {
  const clean: Record<string, string | number | boolean> = {}

  for (const [key, values] of Object.entries(fields)) {
    const value = raw[key as keyof LoginDiagnostic]

    if (typeof value === 'string' && (values as readonly string[]).includes(value)) { clean[key] = value }
  }

  if (!clean.event || !clean.source) { throw new Error('登录诊断类型无效') }

  for (const key of counts) {
    const value = raw[key]

    if (typeof value === 'number' && Number.isSafeInteger(value)) { clean[key] = value }
  }

  for (const key of flags) {
    if (typeof raw[key] === 'boolean') { clean[key] = raw[key] }
  }

  for (const key of identifiers) {
    const value = diagnosticId(raw[key])

    if (value) { clean[key] = value }
  }

  for (const key of fingerprints) {
    const value = raw[key]

    if (typeof value === 'string' && /^[a-f0-9]{12}$/.test(value)) { clean[key] = value }
  }

  return clean as LoginDiagnostic
}
