import type { AndroidBindings } from './android-bindings'
import type { usbAdb, UsbTransport } from './android-usb-adb'
import type { UsbCaller } from './android-usb-session'
import { type PhoneScope, UsbError, type UsbPhone, type UsbReply } from './android-usb-types'

export type DeviceDispatch = (request: {
  path: string
  method: 'POST' | 'GET'
  profile: string
  timeoutMs: number
  body?: { action: string; id?: string } & Partial<PhoneScope> & Record<string, unknown>
}, connection: 'local') => Promise<unknown>

interface Context {
  profile: string
  phone: UsbPhone
  device: UsbTransport
  registry: AndroidBindings
  adb: ReturnType<typeof usbAdb>
  caller: UsbCaller
  signal: AbortSignal
  check: () => void
}

const idField = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value)

export function controlScope(input: unknown): PhoneScope | null {
  if (!input || typeof input !== 'object' || Object.keys(input).length !== 4) { return null }
  const { business, topic, account, epoch } = input as PhoneScope

  if (!idField(business) || !idField(topic) || !idField(account) || !Number.isSafeInteger(epoch) || epoch < 1) { return null }

  return { business, topic, account, epoch }
}

async function send(ctx: Context, id: string, action: 'status' | 'pause' | 'release', scope?: PhoneScope) {
  const { dispatch } = ctx.caller

  if (!dispatch) { return 'unconfirmed' }

  try {
    const result = await dispatch({
      method: 'POST', profile: ctx.profile, path: '/api/plugins/operations/workspaces/phone-control',
      body: { action, id, ...scope }, timeoutMs: 6000
    }, 'local') as { state?: unknown }

    switch (result?.state) {
      case 'held': return 'held'

      case 'waiting': return 'waiting'

      case 'occupied': return 'occupied'

      case 'released': return 'released'

      default: return 'unconfirmed'
    }
  } catch {
    // A timeout may follow a durable hold. Only explicit release can clear the local interlock.
    return 'unconfirmed'
  }
}

export async function refreshControl(ctx: Context) {
  const id = ctx.registry.controlId(ctx.profile, ctx.device.serial)

  if (!id) { return }
  const state = await send(ctx, id, 'status')
  ctx.check()
  ctx.phone.control = state === 'released' ? 'unconfirmed' : state
}

export async function pausePhone(ctx: Context, scope: PhoneScope): Promise<UsbReply> {
  const { registry, device, profile, phone } = ctx
  const id = registry.pause(profile, device.serial)
  phone.control = 'unconfirmed'
  const state = await send(ctx, id, 'pause', scope)
  ctx.check()
  phone.control = state === 'released' ? 'unconfirmed' : state

  return { kind: 'connected', phone }
}

export async function resumePhone(ctx: Context): Promise<UsbReply> {
  const { registry, profile, caller, device, phone, signal, adb, check } = ctx
  const id = registry.controlId(profile, device.serial)

  if (!id || !caller.confirmResume) { throw new UsbError('手机接管状态已变化，请重新连接。') }
  await refreshControl(ctx)

  if (phone.control === 'waiting') { return { kind: 'connected', phone } }

  const app = await adb.screen(device, signal)
  check()

  if (!await caller.confirmResume(phone.name, app.packageName, signal)) { return { kind: 'connected', phone } }
  check()
  const current = await adb.screen(device, signal)

  if (app.windowId !== current.windowId || app.packageName !== current.packageName ||
      await adb.inspect(device, signal) !== phone.apiLevel) {
    throw new UsbError('手机或前台应用已变化，仍保留接管。')
  }

  check()
  const state = await send(ctx, id, 'release')
  check()

  if (state !== 'released') {
    phone.control = state

    return { kind: 'connected', phone }
  }

  registry.resume(profile, device.serial, id)

  return { kind: 'closed' }
}
