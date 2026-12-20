import { changed, ensure, foreground, type PhoneAppContext, phoneReview, same } from './android-app'
import { lab, type PhoneApp } from './android-lesson-adb'
import { type PhoneLesson, type PhoneLessonState, UsbError, type UsbReply } from './android-usb-types'

interface Context extends PhoneAppContext {
  lesson: PhoneLesson
}

export interface LessonReview {
  operation: PhoneLesson['operation']
  phone: string
  origin: string
  app?: PhoneApp
  mode?: PhoneLessonState['mode']
  card?: string
  pin: boolean
}

interface State extends PhoneLessonState {
  review?: string
  claim?: string
  permit?: { id: string; attempt_id: string; operation: string; expires: number }
  app?: PhoneApp
  permission: 'none'
  blocked: boolean
}

const unsupported = '教学记录或运营范围已变化，请刷新并核对当前平台。'
const uncertain = '试跑结果待核对。请保留手机上的结果，仅核对原回执，切勿重复试跑。'
const cards = { q0: '山野漫步 · 沿小径寻找春色', q1: '海岸观潮 · 从栈桥眺望浪花', q2: '书店一日 · 在窗边读一本书' }
const operations = new Set(['status', 'bind', 'sample', 'begin', 'finish', 'discard', 'recheck', 'boardWeb', 'boardPhone', 'boardReceipt', 'boardCancel'])

export function lessonInput(value: unknown): PhoneLesson | null {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 3) { return null }
  const { site, operation, revision } = value as PhoneLesson

  if (typeof site !== 'string' || !/^manual-[a-f0-9]{32}$/.test(site) || !operations.has(operation) ||
    !Number.isSafeInteger(revision) || revision < 0) { return null }

  return { site, operation, revision }
}

function service(ctx: Context) {
  const { registry, profile, device, caller, scope, lesson } = ctx
  const token = registry.deviceAlias(profile, device.serial, lesson.site)
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/workspaces/phone-lesson?' + query
  let review: string | undefined

  return async (action: PhoneLesson['operation'] | 'boardGuard', revision?: number, app?: PhoneApp, sample?: object) => {
    ctx.check()

    if (!caller.dispatch) { throw new UsbError(unsupported) }

    const body = { action, account: scope.account, epoch: scope.epoch, site: lesson.site, device: token,
      ...(action === 'status' ? {} : { review: phoneReview(review) }),
      ...(revision === undefined ? {} : { revision }), ...(app ? { app } : {}), ...(sample ? { sample } : {}) }

    const state = await caller.dispatch({ path, method: 'POST', profile, body, timeoutMs: 5000 }, 'local') as State
    ctx.check()

    if (!state || state.permission !== 'none' || typeof state.blocked !== 'boolean' || !Number.isSafeInteger(state.revision) ||
      typeof state.origin !== 'string' || !state.origin.startsWith('https://') || new URL(state.origin).origin !== state.origin ||
      !['none', 'linked', 'one', 'candidate', 'pending', 'verified', 'drift'].includes(state.stage)) {
      throw new UsbError(unsupported)
    }

    if (action === 'status') {
      // A second status check before a device operation may reject the
      // original review. It must never silently replace it.
      const current = phoneReview(state.review)

      if (review && current !== review) { throw new UsbError(unsupported) }
      review = current
    }

    return state
  }
}

function reply(site: string, state: State, message = ''): UsbReply {
  const { stage, revision, origin, app, login, mode, queries } = state

  return { kind: 'lesson', site, message, state: { stage, revision, origin, login, mode, queries, board: state.board, packageName: app?.package, version: app?.version } }
}

function alreadyClaimed(lesson: PhoneLesson, state: State) {
  const { board } = state

  if (!board || state.revision !== lesson.revision || board.state === 'ready') { return false }

  if (lesson.operation === 'boardReceipt') {
    return board.state === 'saved' && board.owner && board.surface === 'phone'
  }

  return lesson.operation === 'boardPhone' || lesson.operation === 'boardWeb'
}

function boardUpdate(site: string, state: State) {
  const board = state.board

  if (!board || !Object.hasOwn(cards, board.card) || state.stage !== 'verified' || state.blocked ||
    typeof board.owner !== 'boolean' || (board.surface !== 'phone' && board.surface !== 'web') ||
    (board.state !== 'saved' && !(board.state === 'pending' && board.surface === 'phone'))) {
    throw new UsbError(unsupported)
  }

  if (board.owner && board.can_cancel === true && board.state === 'pending') {
    return reply(site, state, '已领取，尚未发放存卡许可。')
  }

  return reply(site, state, board.state === 'saved' ? '这张练习卡已保存，本次没有重复操作。'
    : '这张练习卡已领取，请在原手机核对回执。')
}

const requiredStage: Partial<Record<PhoneLesson['operation'], State['stage']>> = {
  bind: 'none', sample: 'one', begin: 'candidate', finish: 'pending'
}

function allowed(operation: PhoneLesson['operation'], { stage, board }: State) {
  if (stage === 'verified' && board && Object.hasOwn(cards, board.card)) {
    if (operation === 'boardPhone' || operation === 'boardWeb') { return board.state === 'ready' }

    if (operation === 'boardCancel' || operation === 'boardReceipt') {
      return board.state === 'pending' && board.owner === true && board.surface === 'phone' &&
        (operation === 'boardCancel' ? board.can_cancel === true : !board.can_cancel)
    }
  }

  if (operation === 'discard' || operation === 'recheck') { return stage !== 'none' }

  return requiredStage[operation] === stage
}

async function reviewLesson(ctx: Context, request: ReturnType<typeof service>, state: State): Promise<UsbReply> {
  const { caller, lesson, signal, phone } = ctx
  const { site, operation, revision } = lesson

  if (operation === 'status') { return reply(site, state) }

  if (state.blocked && operation !== 'discard') { throw new UsbError('账号正在接管或等待核对，已停止教学。') }

  if (alreadyClaimed(lesson, state)) { return boardUpdate(site, state) }

  if (!allowed(operation, state) || state.revision !== revision || !caller.confirmLesson) { throw new UsbError(unsupported) }
  const initial = operation === 'discard' ? null : await foreground(ctx)
  const app = initial?.app

  if (app && operation !== 'bind' && !same(app, state.app)) { throw new UsbError(changed) }
  const pin = app?.package === lab && ctx.trust.digest !== app.digest

  const card = operation.startsWith('board') && state.board
    ? '演示账号' + (state.login === 'alpha' ? '甲' : '乙') + ' · ' + cards[state.board.card] : undefined

  const confirmed = await caller.confirmLesson({ operation, origin: state.origin, phone: phone.name, app, pin, mode: state.mode, card }, signal)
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

  if (operation === 'boardCancel') {
    const updated = await request(operation, revision, app)

    if (updated.revision !== revision + 1 || updated.stage !== 'verified' ||
      updated.board?.state !== 'ready' || updated.board.card !== state.board?.card) { throw new UsbError(unsupported) }

    return reply(site, updated, '已取消领取。需要存卡时，请在教学场重新选择同一素材，搜索、按原方式填稿，再允许存卡。')
  }

  const sample = await adb.lessons.observe(device, signal)
  await ensure(ctx, initial)

  if (state.login && sample.account !== state.login) { throw new UsbError('演示账号已切换，请回到原账号。') }

  if (operation.startsWith('board')) { return practice(ctx, request, initial, state, sample) }

  if (operation !== 'begin') { return reply(site, await request(operation, revision, app, sample)) }

  return rehearseOnce(ctx, request, initial, state, sample)
}

type Sample = Awaited<ReturnType<Context['adb']['lessons']['observe']>>

function sameLesson(prior: State, current: State) {
  return Boolean(prior.app && same(prior.app, current.app) && current.origin === prior.origin &&
    current.login === prior.login && current.mode === prior.mode)
}

async function recheckSample(ctx: Context, initial: Awaited<ReturnType<typeof foreground>>, sample: Sample,
  confirmScope?: () => Promise<void>) {
  // The OS window and the one-shot sample can change independently while the
  // desktop waits for a permit. Only the original sample may be acted upon.
  await ensure(ctx, initial)
  const latest = await ctx.adb.lessons.observe(ctx.device, ctx.signal)

  if (latest.account !== sample.account || latest.phase !== sample.phase || latest.nonce !== sample.nonce ||
      latest.query !== sample.query || latest.result !== sample.result || latest.draft !== sample.draft) {
    throw new UsbError(changed)
  }

  // Recheck the original desktop review after the phone read, then verify
  // that the app still owns the same foreground window after the response.
  if (confirmScope) { await confirmScope() }
  await ensure(ctx, initial)
}

function pendingCard(prior: State, current: State) {
  return sameLesson(prior, current) && current.stage === 'verified' && current.revision === prior.revision &&
    !current.blocked && current.board?.state === 'pending' && current.board.surface === 'phone' &&
    current.board.owner === true && current.board.card === prior.board?.card && !current.board.can_cancel
}

function livePermit(permit: NonNullable<State['permit']>, started: number) {
  return Number.isFinite(permit.expires) && permit.expires * 1000 > Date.now() && performance.now() - started < 10000
}

function cardPermit(state: State, grant: State, claim: string, started: number) {
  const { permit } = grant

  if (!permit || typeof permit.id !== 'string' || !/^[a-f0-9]{32}$/.test(permit.id) ||
    permit.attempt_id !== claim || permit.operation !== 'lesson_card' || !livePermit(permit, started) ||
    !pendingCard(state, grant)) { throw new UsbError(unsupported) }

  return permit
}

function phoneClaim(prior: State, result: State) {
  if (!result.claim || !/^[a-f0-9]{32}$/.test(result.claim) || !pendingCard(prior, result)) {
    throw new UsbError(unsupported)
  }

  return result.claim
}

async function reconcileClaim(ctx: Context, request: ReturnType<typeof service>, prior: State) {
  // A competing terminal or a lost claim response can both leave the card reserved.
  // Re-read only the local ledger. Never infer a grant from that response.
  const latest = await request('status')

  if (!sameLesson(prior, latest) || latest.revision !== prior.revision ||
      latest.board?.card !== prior.board?.card) { throw new UsbError(unsupported) }

  return boardUpdate(ctx.lesson.site, latest)
}

async function practice(ctx: Context, request: ReturnType<typeof service>, initial: Awaited<ReturnType<typeof foreground>>,
  state: State, sample: Sample): Promise<UsbReply> {
  const { adb, device, signal, lesson: { site, operation, revision } } = ctx
  const { app } = initial

  if (app.version !== '2' || sample.query !== state.board?.card ||
    sample.phase !== (operation === 'boardReceipt' ? 'saved' : 'ready') || sample.draft !== state.mode + sample.query[1]) {
    throw new UsbError('请在教学场核对原素材和填稿方式，再允许存卡或展示原回执。')
  }

  const started = performance.now()
  let result: State

  try {
    result = await request(operation, revision, app, sample)
  } catch (error) {
    if (operation !== 'boardPhone' && operation !== 'boardWeb') { throw error }
    ctx.check()

    return reconcileClaim(ctx, request, state)
  }

  if (operation !== 'boardPhone') { return reply(site, result) }

  try {
    const claim = phoneClaim(state, result)
    await recheckSample(ctx, initial, sample)
    const grant = await request('boardGuard', revision, app, { ...sample, claim })
    const permit = cardPermit(state, grant, claim, started)

    const confirmScope = async () => {
      if (!pendingCard(state, await request('status')) || !livePermit(permit, started)) {
        throw new UsbError(unsupported)
      }
    }

    await confirmScope()
    await recheckSample(ctx, initial, sample, confirmScope)

    if (!livePermit(permit, started)) { throw new UsbError(unsupported) }
    ctx.check()
    await adb.lessons.saveCard(device, signal, sample.nonce, permit.id)
    await ensure(ctx, initial)
    const receipt = await adb.lessons.observe(device, signal)
    await ensure(ctx, initial)

    if (receipt.phase !== 'saved' || receipt.nonce !== sample.nonce || receipt.permit !== permit.id) { throw new UsbError(unsupported) }

    return reply(site, await request('boardReceipt', revision, app, receipt))
  } catch {
    ctx.check()

    return reply(site, result, '存卡结果未确认。请点「查看关联记录」核对领取状态，切勿再次保存。')
  }
}

async function rehearseOnce(ctx: Context, request: ReturnType<typeof service>, initial: Awaited<ReturnType<typeof foreground>>,
  state: State, sample: Awaited<ReturnType<Context['adb']['lessons']['observe']>>): Promise<UsbReply> {
  const { adb, device, signal, lesson: { site, revision } } = ctx
  const { app } = initial
  const pending = await request('begin', revision, app, sample)

  try {
    if (pending.stage !== 'pending' || !pending.mode || pending.blocked || pending.revision !== revision + 1 ||
      !sameLesson(state, pending) || sample.phase !== 'armed') {
      throw new UsbError(uncertain)
    }

    const confirmScope = async () => {
      const current = await request('status')

      if (current.blocked || current.stage !== 'pending' || current.revision !== pending.revision || !sameLesson(state, current)) {
        throw new UsbError(uncertain)
      }
    }

    await confirmScope()
    await recheckSample(ctx, initial, sample, confirmScope)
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
