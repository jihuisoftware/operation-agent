import type { AndroidBindings } from './android-bindings'
import type { DisplayedDraft } from './android-draft-feedback'
import type { PhoneApp } from './android-lesson-adb'
import type { usbAdb, UsbTransport } from './android-usb-adb'
import type { UsbCaller } from './android-usb-session'
import { type PhoneScope, UsbError, type UsbPhone } from './android-usb-types'

export interface PhoneAppContext {
  device: UsbTransport
  adb: ReturnType<typeof usbAdb>
  registry: AndroidBindings
  caller: UsbCaller
  phone: UsbPhone
  profile: string
  scope: PhoneScope
  signal: AbortSignal
  check: () => void
  trust: { digest?: string; draft?: DisplayedDraft }
}

export const changed = '前台应用、版本或安装来源已变化。已停止操作，请在手机上核对。'

export function phoneReview(value: unknown) {
  if (typeof value !== 'string' || !/^[0-9a-f]{64}$/.test(value)) {
    throw new UsbError('无法核对本次手机操作，请更新本机服务后重新确认。')
  }

  return value
}

export function same(a: PhoneApp, b?: PhoneApp) {
  return a.package === b?.package && a.version === b.version && a.digest === b.digest && a.installer === b.installer
}

export async function foreground(ctx: PhoneAppContext) {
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

export async function ensure(ctx: PhoneAppContext, start: Awaited<ReturnType<typeof foreground>>) {
  const current = await foreground(ctx)

  if (!same(current.app, start.app) || start.window !== current.window) { throw new UsbError(changed) }
}
