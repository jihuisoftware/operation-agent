import type { AndroidBindings } from './android-bindings'
import { lab, type PhoneApp } from './android-lesson-adb'
import type { usbAdb, UsbTransport } from './android-usb-adb'
import type { UsbCaller } from './android-usb-session'
import { type PhoneLesson, type PhoneLessonState, type PhoneScope, UsbError, type UsbPhone, type UsbReply } from './android-usb-types'

interface Context {
  device: UsbTransport
  adb: ReturnType<typeof usbAdb>
  registry: AndroidBindings
  caller: UsbCaller
  phone: UsbPhone
  profile: string
  scope: PhoneScope
  lesson: PhoneLesson
  signal: AbortSignal
  check: () => void
  trust: { digest?: string }
}

export interface LessonReview {
  operation: PhoneLesson['operation']
  phone: string
  origin: string
  app?: PhoneApp
  mode?: PhoneLessonState['mode']
  pin: boolean
}

interface State extends PhoneLessonState {
  app?: PhoneApp
  permission: 'none'
  blocked: boolean
}

const unsupported = '教学记录或运营范围已变化，请刷新并核对当前平台。'
const changed = '前台应用、版本或安装来源已变化。已停止教学，请在手机上核对。'
const uncertain = '试跑结果待核对。请保留手机上的结果，仅核对原回执，切勿重复试跑。'
const operations = new Set(['status', 'bind', 'sample', 'begin', 'finish', 'discard', 'recheck'])

export function lessonInput(value: unknown): PhoneLesson | null {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 3) { return null }
  const { site, operation, revision } = value as PhoneLesson

  if (typeof site !== 'string' || !/^manual-[a-f0-9]{32}$/.test(site) || !operations.has(operation) ||
    !Number.isSafeInteger(revision) || revision < 0) { return null }

  return { site, operation, revision }
}

function service(ctx: Context) {
  const { registry, profile, device, caller, scope, lesson } = ctx
  const token = registry.lessonDevice(profile, device.serial, lesson.site)
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/workspaces/phone-lesson?' + query

  return async (action: PhoneLesson['operation'], revision?: number, app?: PhoneApp, sample?: object) => {
    ctx.check()

    if (!caller.dispatch) { throw new UsbError(unsupported) }

    const body = { action, account: scope.account, epoch: scope.epoch, site: lesson.site, device: token,
      ...(revision === undefined ? {} : { revision }), ...(app ? { app } : {}), ...(sample ? { sample } : {}) }

    const state = await caller.dispatch({ path, method: 'POST', profile, body, timeoutMs: 5000 }, 'local') as State
    ctx.check()

    if (!state || state.permission !== 'none' || typeof state.blocked !== 'boolean' || !Number.isSafeInteger(state.revision) ||
      typeof state.origin !== 'string' || !state.origin.startsWith('https://') || new URL(state.origin).origin !== state.origin ||
      !['none', 'linked', 'one', 'candidate', 'pending', 'verified', 'drift'].includes(state.stage)) {
      throw new UsbError(unsupported)
    }

    return state
  }
}

function reply(site: string, state: State, message = ''): UsbReply {
  const { stage, revision, origin, app, login, mode, queries } = state

  return { kind: 'lesson', site, message, state: { stage, revision, origin, login, mode, queries, packageName: app?.package, version: app?.version } }
}

function same(a: PhoneApp, b?: PhoneApp) {
  return a.package === b?.package && a.version === b.version && a.digest === b.digest && a.installer === b.installer
}

async function foreground(ctx: Context) {
  const { device, signal, adb } = ctx
  ctx.check()
  const before = await adb.screen(device, signal)

  if (await adb.inspect(device, signal) !== ctx.phone.apiLevel) { throw new UsbError(changed) }
  const app = await adb.lessons.identify(device, signal, before.packageName)
  const current = await adb.screen(device, signal)
  ctx.check()

  if (before.windowId !== current.windowId || app.package !== current.packageName) { throw new UsbError(changed) }

  return { app, window: current.windowId }
}

async function ensure(ctx: Context, start: Awaited<ReturnType<typeof foreground>>) {
  const current = await foreground(ctx)

  if (!same(current.app, start.app) || start.window !== current.window) { throw new UsbError(changed) }
}

function allowed(operation: PhoneLesson['operation'], stage: State['stage']) {
  return operation === 'bind' && stage === 'none' || operation === 'sample' && stage === 'one' ||
    operation === 'begin' && stage === 'candidate' || operation === 'finish' && stage === 'pending' ||
    (operation === 'discard' || operation === 'recheck') && stage !== 'none'
}

async function reviewLesson(ctx: Context, request: ReturnType<typeof service>, state: State): Promise<UsbReply> {
  const { caller, lesson, signal, phone } = ctx
  const { site, operation, revision } = lesson

  if (operation === 'status') { return reply(site, state) }

  if (state.blocked && operation !== 'discard') { throw new UsbError('账号正在接管或等待核对，已停止教学。') }

  if (!allowed(operation, state.stage) || state.revision !== revision || !caller.confirmLesson) { throw new UsbError(unsupported) }
  const initial = operation === 'discard' ? null : await foreground(ctx)
  const app = initial?.app

  if (app && operation !== 'bind' && !same(app, state.app)) { throw new UsbError(changed) }
  const pin = app?.package === lab && ctx.trust.digest !== app.digest
  const confirmed = await caller.confirmLesson({ operation, origin: state.origin, phone: phone.name, app, pin, mode: state.mode }, signal)
  ctx.check()

  if (!confirmed) { return reply(site, state, '本次操作已取消。') }

  if (!initial || !app) { return reply(site, await request('discard', revision), '已移除本机授权范围内的关联与示范。') }
  await ensure(ctx, initial)

  if (pin) { ctx.trust.digest = app.digest }

  return applyReviewed(ctx, request, initial, state)
}

async function applyReviewed(ctx: Context, request: ReturnType<typeof service>,
  initial: Awaited<ReturnType<typeof foreground>>, state: State): Promise<UsbReply> {
  const { device, signal, adb, lesson: { operation, site, revision } } = ctx
  const { app } = initial

  if (operation === 'recheck') {
    const current = await request('status')

    if (current.blocked || current.revision !== revision || !same(app, current.app)) { throw new UsbError(changed) }

    return reply(site, state, '前台应用的基础安装包、来源和版本一致。未核验手机登录账号。')
  }

  if (app.package !== lab) {
    if (operation !== 'bind') { throw new UsbError(changed) }

    return reply(site, await request('bind', revision, app))
  }

  const sample = await adb.lessons.observe(device, signal)
  await ensure(ctx, initial)

  if (state.login && sample.account !== state.login) { throw new UsbError('演示账号已切换，请回到原账号。') }

  if (operation !== 'begin') { return reply(site, await request(operation, revision, app, sample)) }

  return rehearseOnce(ctx, request, initial, state, sample)
}

async function rehearseOnce(ctx: Context, request: ReturnType<typeof service>, initial: Awaited<ReturnType<typeof foreground>>,
  state: State, sample: Awaited<ReturnType<Context['adb']['lessons']['observe']>>): Promise<UsbReply> {
  const { adb, device, signal, lesson: { site, revision } } = ctx
  const { app } = initial
  const pending = await request('begin', revision, app, sample)

  try {
    if (pending.stage !== 'pending' || !pending.mode || state.mode !== pending.mode || sample.phase !== 'armed') {
      throw new UsbError(uncertain)
    }

    await ensure(ctx, initial)
    const current = await request('status')

    if (current.blocked || current.stage !== 'pending' || current.revision !== pending.revision || !same(app, current.app)) {
      throw new UsbError(uncertain)
    }

    ctx.check()
    await adb.lessons.rehearse(device, signal, sample.nonce, pending.mode)
    await ensure(ctx, initial)
    const receipt = await adb.lessons.observe(device, signal)
    await ensure(ctx, initial)

    return reply(site, await request('finish', pending.revision, app, receipt))
  } catch {
    ctx.check()

    return reply(site, pending, uncertain)
  }
}

export async function phoneLesson(ctx: Context): Promise<UsbReply> {
  try {
    const request = service(ctx)

    return await reviewLesson(ctx, request, await request('status'))
  } catch (error) {
    if (error instanceof UsbError) { throw error }
    throw new UsbError('教学操作未确认。请刷新记录，核对应用、示范样例及账号状态。')
  }
}
