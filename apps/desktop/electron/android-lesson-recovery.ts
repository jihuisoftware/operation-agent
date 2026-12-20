import type { PhoneAppContext } from './android-app'
import { type PhoneRecovery, UsbError, type UsbReply } from './android-usb-types'

const changed = '无法核对这台手机的待办，请在原配置、业务和主题下重新选择设备。'

export function recoverySites(value: unknown): string[] | null {
  if (!Array.isArray(value) || !value.length || value.length > 4096 ||
    !value.every(site => typeof site === 'string' && /^manual-[a-f0-9]{32}$/.test(site)) ||
    new Set(value).size !== value.length) { return null }

  return value
}

function items(reply: unknown, sites: string[]): PhoneRecovery[] {
  const pending = (reply as { pending?: unknown })?.pending

  if (!Array.isArray(pending) || pending.length > sites.length) { throw new UsbError(changed) }
  const remaining = new Set(sites)

  return pending.map(row => {
    if (!row || !remaining.delete(row.site) || !['card', 'trial', 'reservation'].includes(row.kind) ||
      !['q0', 'q1', 'q2'].includes(row.card) || !['alpha', 'beta'].includes(row.login)) { throw new UsbError(changed) }

    return { site: row.site, kind: row.kind, login: row.login, card: row.card }
  })
}

/** Read existing aliases only. Device contents and approval tokens never enter this projection. */
export async function recoveries(ctx: PhoneAppContext, sites: string[]): Promise<UsbReply> {
  const { caller, profile, device, registry, scope, adb, signal } = ctx

  const path = '/api/plugins/operations/workspaces/phone-lesson?' +
    new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })

  const pending: PhoneRecovery[] = []
  ctx.check()

  if (!caller.dispatch || await adb.inspect(device, signal) !== ctx.phone.apiLevel) { throw new UsbError(changed) }
  await adb.screen(device, signal)

  for (let index = 0; index < sites.length; index += 128) {
    ctx.check()
    const group = sites.slice(index, index + 128)
    const devices = registry.lessonAliases(profile, device.serial, group)
    const body = { action: 'recoveries', account: scope.account, epoch: scope.epoch, devices }
    const result = await caller.dispatch({ path, method: 'POST', profile, body, timeoutMs: 5000 }, 'local')
    pending.push(...items(result, Object.keys(devices)))
  }

  await adb.validate(device, signal)
  ctx.check()

  return { kind: 'recoveries', pending }
}
