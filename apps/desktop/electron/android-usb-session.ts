import { randomUUID } from 'node:crypto'

import { type ArticleReview, phoneArticle } from './android-article'
import type { AndroidBindings, PhoneBinding } from './android-bindings'
import { controlScope, type DeviceDispatch, pausePhone, refreshControl, resumePhone } from './android-control'
import { draftChoice, type DraftReview, showDraft } from './android-draft'
import { type DisplayedDraft, type MarkReview, receiveMark } from './android-draft-feedback'
import { assetInput, copyHistory, type ExportReview, locationOf, transferAsset } from './android-export'
import { lessonInput, type LessonReview, phoneLesson } from './android-lesson'
import { recoveries, recoverySites } from './android-lesson-recovery'
import { type MetricsReview, phoneMetrics } from './android-metrics'
import { phoneReference, type ReferenceReview } from './android-reference'
import { usbAdb, type UsbTransport } from './android-usb-adb'
import { type CopyAction, type UsbChoice, UsbError, type UsbPhone, type UsbReply, type UsbRequest } from './android-usb-types'

interface Selection {
  device?: UsbTransport
  binding?: PhoneBinding
  hardware: string
  choice: UsbChoice
}

interface Session {
  owner: number
  history: boolean
  lastCheck?: number
  invalidatedDuringScan?: Set<string>
  trust?: { digest?: string; draft?: DisplayedDraft }
  profile: string
  expires: number
  choices: Selection[]
  selected?: Selection
  phone?: UsbPhone
  pending?: AbortController
  operationTicket?: string
  notify?: (ticket: string) => void
}

export interface UsbCaller {
  confirmDraft?: (review: DraftReview, signal: AbortSignal) => Promise<boolean>
  confirmMark?: (review: MarkReview, signal: AbortSignal) => Promise<boolean>
  confirmMetrics?: (review: MetricsReview, signal: AbortSignal) => Promise<boolean>
  confirmArticle?: (review: ArticleReview, signal: AbortSignal) => Promise<boolean>
  confirmReference?: (review: ReferenceReview, signal: AbortSignal) => Promise<boolean>
  confirmLesson?: (review: LessonReview, signal: AbortSignal) => Promise<boolean>
  dispatch?: DeviceDispatch
  confirmResume?: (name: string, packageName: string, signal: AbortSignal) => Promise<boolean>
  confirmExport?: (info: ExportReview, signal: AbortSignal) => Promise<boolean>
  id: number
  current: () => boolean
  notify?: (ticket: string) => void
  authorize?: (action: 'pair' | 'forget', label: string, signal: AbortSignal) => Promise<boolean>
  confirm: (name: string, signal: AbortSignal, packageName?: string) => Promise<boolean>
}

const invalid = '手机连接已失效，请重新选择设备。'
const denied = '仅当前本地桌面窗口可操作手机。'

function pairingInput(body: Record<string, unknown>) {
  const { address, code } = body

  if (Object.keys(body).length !== 6 || typeof address !== 'string' || address.length > 21 ||
    typeof code !== 'string' || !/^\d{6}$/.test(code)) { return null }

  return { address, code }
}

const ticketActions = ['open', 'check', 'frame', 'close', 'forget', 'verify', 'resume'] as const

function copyAction(action: unknown): action is CopyAction {
  return action === 'export' || action === 'copies' || action === 'recheckCopy'
}

function libraryHistory(request: UsbRequest) {
  return request.action === 'copies' && request.ticket === undefined
}

function startsSession(request: UsbRequest) {
  return ['list', 'wifi', 'pair'].includes(request.action) || libraryHistory(request)
}

function scopedRequest(body: Record<string, unknown>, action: unknown, ticket: string, profile: string,
  connectionId: 'local'): UsbRequest | null {
  const scope = controlScope(body.scope)

  if (!scope) {return null}

  if (action === 'draft') {
    const draft = draftChoice(body.draft)

    return draft && { action, profile, connectionId, ticket, scope, draft }
  }

  if (action === 'article' && typeof body.site === 'string' && /^manual-[a-f0-9]{32}$/.test(body.site)) {
    return { action, profile, connectionId, ticket, scope, site: body.site }
  }

  if (action === 'recoveries') {
    const sites = recoverySites(body.sites)

    return sites && { action, profile, connectionId, ticket, scope, sites }
  }

  if (action === 'lesson') {
    const lesson = lessonInput(body.lesson)

    return lesson && { action, profile, connectionId, ticket, scope, lesson }
  }

  return null
}

function ticketRequest(body: Record<string, unknown>, action: unknown, size: number, ticket: string,
  profile: string, connectionId: 'local'): UsbRequest | null {
  if (size === 6) {return scopedRequest(body, action, ticket, profile, connectionId)}

  if ((action === 'pause' || action === 'reference' || action === 'metrics' || action === 'draftFeedback') && size === 5) {
    const scope = controlScope(body.scope)

    return scope && { action, profile, connectionId, ticket, scope }
  }

  if (copyAction(action) && size === 5) {
    const asset = assetInput(body.asset)

    return asset && { action, profile, connectionId, ticket, asset }
  }

  const supported = ticketActions.find(key => key === action)

  if (size !== 4 || !supported) { return null }

  return { action: supported, profile, connectionId, ticket }
}

export function usbRequest(value: unknown): UsbRequest | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) { return null }
  const body = value as Record<string, unknown>
  const { action, profile, connectionId, ticket } = body

  if (connectionId !== 'local' || typeof profile !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(profile)) { return null }

  const size = Object.keys(body).length

  if ((action === 'list' || action === 'wifi') && size === 3) { return { action, profile, connectionId } }

  if (action === 'copies' && size === 4 && !('ticket' in body)) {
    const asset = assetInput(body.asset)

    return asset && { action, profile, connectionId, asset }
  }

  if (typeof ticket !== 'string' || !/^[a-f0-9-]{36}$/.test(ticket)) { return null }

  if (action === 'pair') {
    const input = pairingInput(body)

    return input && { action, profile, connectionId, ticket, ...input }
  }

  return ticketRequest(body, action, size, ticket, profile, connectionId)
}

export function createUsbSession(adb = usbAdb(), now: () => number = Date.now, registry?: AndroidBindings) {
  // Discovery is replaceable. A confirmed selection lives until its own ticket ends.
  const sessions = new Set<Session>()
  const recent = new Map<number, number[]>()

  function release(session: Session, notify = false) {
    if (!sessions.delete(session)) { return }
    session.pending?.abort()
    const ticket = session.selected?.choice.ticket

    if (notify && ticket) { session.notify?.(ticket) }
  }

  function revoke(id: number, notify = false) {
    for (const session of sessions) {
      if (session.owner === id) { release(session, notify) }
    }
  }

  function lookup(id: number, request: UsbRequest) {
    const starting = startsSession(request)
    const ticket = request.ticket

    for (const session of sessions) {
      if (session.owner !== id || session.profile !== request.profile) { continue }

      if (starting) {
        if (!session.selected && session.history === libraryHistory(request)) { return session }
      } else if (ticket && (session.selected?.choice.ticket === ticket || session.operationTicket === ticket ||
        session.choices.some(item => item.choice.ticket === ticket))) { return session }
    }
  }

  function retire(profile: string, renamed?: string | null) {
    for (const session of sessions) {
      if (session.profile === profile) { release(session, true) }
    }

    return registry?.retire(profile, renamed)
  }

  function expire() {
    const time = now()

    for (const session of sessions) {
      if (time >= session.expires) { release(session, true) }
    }

    for (const [id, calls] of recent) {
      if (calls.at(-1)! <= time - 10000) { recent.delete(id) }
    }
  }

  function busy(hardware: string) {
    for (const session of sessions) {
      if (session.selected?.hardware === hardware) { return true }
    }

    return false
  }

  function check(caller: UsbCaller, session: Session) {
    if (session.selected?.binding && !registry?.current(session.selected.binding)) { throw new UsbError(invalid) }

    if (session.owner !== caller.id || !sessions.has(session) || now() >= session.expires || !caller.current()) {
      throw new UsbError(invalid)
    }
  }

  async function list(caller: UsbCaller, session: Session, signal: AbortSignal): Promise<UsbReply> {
    const invalidated = new Set<string>()
    session.invalidatedDuringScan = invalidated
    const devices = await adb.devices(signal)
    check(caller, session)
    delete session.invalidatedDuringScan
    session.choices = devices.slice(0, 16).map((device, index) => {
      const hardware = registry?.hardware(device.serial) ?? device.serial

      if (invalidated.has(hardware)) { throw new UsbError(invalid) }
      const occupied = busy(hardware) || registry?.owned(session.profile, device.serial) === false

      const choice: UsbChoice = {
        ticket: randomUUID(),
        name: occupied ? '设备不可用' : `USB ${index + 1} · ${device.model}`,
        state: occupied ? 'occupied' : device.state
      }

      return { device, choice, hardware }
    })

    return { kind: 'devices', devices: session.choices.map(item => item.choice) }
  }

  function invalidate(hardware: string, except: Session) {
    for (const session of sessions) {
      session.invalidatedDuringScan?.add(hardware)

      if (session !== except && (session.selected?.hardware === hardware || session.choices.some(item => item.hardware === hardware))) {
        release(session, true)
      }
    }
  }

  async function wireless(caller: UsbCaller, request: UsbRequest, session: Session, signal: AbortSignal): Promise<UsbReply> {
    if (!registry || !caller.authorize) { throw new UsbError('此版本不支持无线配对。') }
    const { profile } = session

    if (request.action === 'pair') {
      adb.wifi.checkAddress(request.address!)
      const revision = registry.revision()

      if (!await caller.authorize('pair', request.address!, signal)) { return { kind: 'closed' } }
      check(caller, session)
      const paired = await adb.wifi.pair(request.address!, request.code!, signal)
      check(caller, session)

      if (busy(registry.hardware(paired.serial))) {
        throw new UsbError('该手机正在使用，请先核对手机的系统配对记录。')
      }

      const bound = registry.bind(profile, paired.serial, paired.guid, revision)
      invalidate(bound.hardware, session)
    }

    if (request.action === 'forget') {
      const choice = session.choices.find(row => row.choice.ticket === request.ticket)

      if (!choice?.binding || !registry.current(choice.binding)) { throw new UsbError(invalid) }

      if (!await caller.authorize('forget', choice.choice.name, signal)) { return { kind: 'closed' } }
      check(caller, session)
      registry.remove(profile, choice.binding)
      invalidate(choice.hardware, session)
    }

    const cleanup = request.action === 'pair' ? undefined : registry.lastCleanup(profile)
    session.choices = registry.list(profile).map(binding => ({
      binding, hardware: binding.hardware,
      choice: { ticket: randomUUID(), name: 'Wi-Fi 手机 · ' + binding.id.slice(0, 8), wireless: true,
        state: busy(binding.hardware) ? 'occupied' : 'device' }
    }))

    return { kind: 'devices', devices: session.choices.map(item => item.choice), ...(cleanup ? { cleanup } : {}) }
  }

  async function connect(caller: UsbCaller, session: Session, ticket: string, signal: AbortSignal): Promise<UsbReply> {
    const selected = session.choices.find(row => row.choice.ticket === ticket)

    if (!selected || selected.choice.state !== 'device' || busy(selected.hardware) ||
      (selected.binding && !registry?.current(selected.binding)) ||
      (selected.device && registry?.owned(session.profile, selected.device.serial) === false)) {
      throw new UsbError('所选设备不可用，请刷新。')
    }

    // Reserve before awaiting the native prompt so simultaneous windows cannot both claim.
    session.notify = caller.notify
    session.selected = selected
    session.choices = []

    if (!await caller.confirm(selected.choice.name, signal)) {
      release(session)

      return { kind: 'closed' }
    }

    check(caller, session)
    const binding = selected.binding

    if (binding && registry) {
      selected.device = await adb.wifi.resolve((serial, guid) => registry.matches(binding, serial, guid), signal)
      check(caller, session)
    }

    if (!selected.device) { throw new UsbError(invalid) }
    const apiLevel = await adb.inspect(selected.device, signal)
    check(caller, session)
    session.phone = { name: selected.choice.name, ticket, apiLevel }
    const pending = registry?.pendingCopy(session.profile, selected.device.serial)

    if (pending) { session.phone.pending = locationOf(pending) }

    if (registry) {
      session.phone.label = registry.label(session.profile, selected.device.serial)
      await refreshControl({ phone: session.phone, profile: session.profile, registry, adb, caller,
        device: selected.device, signal, check: () => check(caller, session) })
    }

    return { kind: 'connected', phone: session.phone }
  }

  async function manual(caller: UsbCaller, request: UsbRequest, session: Session, signal: AbortSignal): Promise<UsbReply> {
    const device = session.selected?.device
    const phone = session.phone

    if (!registry || !phone || !device) { throw new UsbError(invalid) }
    const ctx = { phone, device, registry, profile: session.profile, adb, caller, signal, check: () => check(caller, session) }

    if (request.action === 'pause' && request.scope && !phone.control) { return pausePhone(ctx, request.scope) }

    if (request.action === 'resume' && phone.control) {
      const result = await resumePhone(ctx)

      if (result.kind === 'closed') { release(session) }

      return result
    }

    if (request.action !== 'check') { throw new UsbError('手机正在人工接管，请先结束接管。') }
    await adb.validate(device, signal)
    ctx.check()
    await refreshControl(ctx)

    return { kind: 'connected', phone }
  }

  function appAction(caller: UsbCaller, request: UsbRequest, session: Session, signal: AbortSignal) {
    const { phone, selected } = session

    if (!phone || !selected?.device || !request.scope || !registry) { throw new UsbError(invalid) }

    if (phone.pending) { throw new UsbError('请先核对上次图片传输结果。') }

    if (phone.apiLevel < 30) { throw new UsbError('此操作需要 Android 11 或更高版本。') }

    const ctx = {
      phone, caller, signal, registry, adb, profile: session.profile, scope: request.scope,
      device: selected.device, trust: session.trust ??= {}, check: () => check(caller, session)
    }

    if (request.action === 'reference') { return phoneReference(ctx) }

    if (request.action === 'metrics') { return phoneMetrics(ctx) }

    if (request.action === 'draft' && request.draft) {return showDraft(ctx, request.draft)}

    if (request.action === 'draftFeedback') {return receiveMark(ctx)}

    if (request.action === 'article' && request.site) { return phoneArticle(ctx, request.site) }

    if (request.action === 'recoveries' && request.sites) { return recoveries(ctx, request.sites) }

    if (!request.lesson) { throw new UsbError(invalid) }

    return phoneLesson({ ...ctx, lesson: request.lesson })
  }

  function localHistory(caller: UsbCaller, request: UsbRequest, session: Session) {
    if (!request.asset || !registry) { throw new UsbError(invalid) }

    return copyHistory({ registry, profile: session.profile, dispatch: caller.dispatch, check: () => check(caller, session) }, request.asset)
  }

  async function perform(caller: UsbCaller, request: UsbRequest, session: Session, signal: AbortSignal): Promise<UsbReply> {
    if (request.action === 'list') { return list(caller, session, signal) }

    if (request.action === 'wifi' || request.action === 'pair' || request.action === 'forget') {
      return wireless(caller, request, session, signal)
    }

    if (request.action === 'open') { return connect(caller, session, request.ticket!, signal) }

    if (libraryHistory(request)) { return localHistory(caller, request, session) }
    const { phone, selected } = session

    if (!phone || !selected?.device || phone.ticket !== request.ticket) { throw new UsbError(invalid) }

    if (phone.control || request.action === 'pause' || request.action === 'resume') {
      return manual(caller, request, session, signal)
    }

    if (['lesson', 'recoveries', 'reference', 'article', 'metrics', 'draft', 'draftFeedback'].includes(request.action)) { return appAction(caller, request, session, signal) }

    if (request.action === 'verify' || copyAction(request.action)) {
      if (!registry || (request.action !== 'verify' && !request.asset)) { throw new UsbError(invalid) }

      return transferAsset({
        phone, adb, device: selected.device, registry, profile: session.profile, signal,
        dispatch: caller.dispatch, confirmExport: caller.confirmExport, check: () => check(caller, session)
      }, request.action, request.asset)
    }

    return observePhone(caller, session, signal, phone, selected.device, request.action)
  }

  async function observePhone(caller: UsbCaller, session: Session, signal: AbortSignal, phone: UsbPhone,
    device: UsbTransport, action: UsbRequest['action']): Promise<UsbReply> {
    if (action === 'check') {
      await adb.validate(device, signal)
    } else {
      if (action !== 'frame') { throw new UsbError(invalid) }

      const frame = await adb.preview(device, signal, async app => {
        check(caller, session)
        const approved = await caller.confirm(phone.name, signal, app)
        check(caller, session)

        return approved
      })

      check(caller, session)

      if (frame) { return { kind: 'frame', phone, ...frame } }
    }

    check(caller, session)

    return { kind: 'connected', phone }
  }

  function interrupt(request: UsbRequest, old?: Session) {
    if (request.action !== 'pause' || !old?.phone || old.phone.control || old.phone.ticket !== request.ticket ||
      old.profile !== request.profile || !request.scope) { return false }

    // Replace the session before awaiting anything. A late result or timer can only retire its own session.
    release(old)

    return { ...old, phone: { ...old.phone }, pending: undefined, expires: now() + 30000 }
  }

  function retryDelay(id: number, request: UsbRequest, session?: Session) {
    const time = now()

    // A routine heartbeat on one phone must not spend another phone's user-action budget.
    if (request.action === 'check' && session?.phone && time - (session.lastCheck ?? -Infinity) >= 4500) {
      session.lastCheck = time

      return 0
    }

    const calls = (recent.get(id) ?? []).filter(stamp => stamp > time - 10000)

    if (calls.length >= 10) { return calls[0] + 10000 - time }
    recent.set(id, [...calls, time])

    return 0
  }

  async function invoke(caller: UsbCaller, request: UsbRequest): Promise<UsbReply> {
    expire()

    if (!caller.current()) { return { kind: 'error', message: denied } }
    const existing = lookup(caller.id, request)
    const interrupted = interrupt(request, existing)
    const old = interrupted || existing

    if (request.action === 'close') {
      if (old) { release(old) }

      return { kind: 'closed' }
    }

    if (old?.pending || (old?.selected && request.ticket !== old.selected.choice.ticket)) {
      return { kind: 'error', message: '手机正在使用中，请先断开当前连接。' }
    }

    const retryAfterMs = interrupted ? 0 : retryDelay(caller.id, request, old)

    if (retryAfterMs) {
      return { kind: 'error', retryAfterMs, message: `操作过于频繁，本次未执行。请在 ${Math.ceil(retryAfterMs / 1000)} 秒后重试。` }
    }

    const session: Session | undefined = startsSession(request)
      ? { owner: caller.id, profile: request.profile, history: libraryHistory(request), expires: now() + 60000, choices: [] }
      : old

    if (!session || session.profile !== request.profile) { return { kind: 'error', message: invalid } }
    const pending = new AbortController()
    session.pending = pending
    session.operationTicket = request.ticket

    if (old && old !== session) { release(old) }
    sessions.add(session)

    const timer = setTimeout(() => {
      if (session.pending === pending) { release(session) }
    }, 45000)

    try {
      const result = await perform(caller, request, session, pending.signal)

      if (result.kind !== 'closed') { check(caller, session) }
      session.expires = now() + (session.phone ? 30000 : 60000)

      return result
    } catch (error) {
      release(session)

      return { kind: 'error', message: error instanceof UsbError ? error.message : invalid }
    } finally {
      clearTimeout(timer)
      session.pending = undefined
      session.operationTicket = undefined

      if (session.history) { release(session) }
    }
  }

  return { invoke, revoke, retire, expire, reset: () => { for (const session of sessions) { release(session, true) } } }
}
