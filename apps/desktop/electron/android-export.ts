import { createHash, randomUUID } from 'node:crypto'

import type { AndroidBindings, PhoneCopy } from './android-bindings'
import type { Run, usbAdb, UsbTransport } from './android-usb-adb'
import { type CopyAction, type PhoneAsset, UsbError, type UsbPhone, type UsbReply } from './android-usb-types'

export type AssetDispatch = (request: { path: string; profile: string; method: 'GET'; timeoutMs: number }, connection: 'local') => Promise<unknown>
export interface ExportReview {
  existing: boolean
  workspace: string
  phone: string
  name: string
  location: string
  size?: number
  digest: string
}

interface LocalAssets {
  profile: string
  registry: AndroidBindings
  dispatch?: AssetDispatch
  check: () => void
}

interface Transfer extends LocalAssets {
  phone: UsbPhone
  device: UsbTransport
  adb: ReturnType<typeof usbAdb>
  confirmExport?: (info: ExportReview, signal: AbortSignal) => Promise<boolean>
  signal: AbortSignal
}

const unavailable = '无法核对图片授权或版本，请重新选择已授权的素材。'
const uncertain = '传输结果待核对。请重连同一手机，核对下载目录，切勿重复发送。'
const max = 20 * 1024 * 1024

class ChangedFile extends UsbError {}

export function assetInput(value: unknown): PhoneAsset | null {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 4) { return null }
  const { business, topic, digest, covers } = value as PhoneAsset

  if (typeof business !== 'string' || !/^[a-f0-9]{32}$/.test(business) ||
      typeof topic !== 'string' || !/^[a-f0-9]{32}$/.test(topic) ||
      typeof digest !== 'string' || !/^[a-f0-9]{64}$/.test(digest) || typeof covers !== 'boolean') { return null }

  return { business, topic, digest, covers }
}

export const locationOf = (copy: PhoneCopy) => 'Download/Operations-' + copy.id + '/image.' + copy.suffix

interface WorkspaceRow {
  id: string
  name: string
  business_id?: string
  archived: number
  paused?: number
}

async function workspace(ctx: LocalAssets, ref: PhoneAsset) {
  const catalog = await get(ctx, 'workspaces') as {
    current_business_id: string; run_epoch: number; businesses: WorkspaceRow[]; topics: WorkspaceRow[]
  }

  const business = catalog.businesses.find(row => row.id === ref.business)
  const topic = catalog.topics.find(row => row.business_id === ref.business && row.id === ref.topic)

  if (catalog.current_business_id !== ref.business || !Number.isSafeInteger(catalog.run_epoch) ||
      business?.archived !== 0 || business.paused !== 0 || topic?.archived !== 0) { throw new UsbError(unavailable) }

  const label = [business.name, topic.name].map(value => value.replace(/[\p{Cc}\p{Cf}]/gu, ' ').slice(0, 80)).join(' · ')

  return { epoch: catalog.run_epoch, label }
}

// Only the main process builds these paths. The host supplies its normal profile-aware GET dispatcher.
async function get(ctx: LocalAssets, suffix: string) {
  const { dispatch, profile } = ctx

  if (!dispatch) { throw new UsbError(unavailable) }
  ctx.check()
  const path = '/api/plugins/operations/' + suffix
  const response = await dispatch({ path, method: 'GET', profile, timeoutMs: 5000 }, 'local')
  ctx.check()

  return response
}

async function metadata(ctx: LocalAssets, ref: PhoneAsset) {
  const params = new URLSearchParams({ business_id: ref.business, topic_id: ref.topic })

  const result = await get(ctx, 'library/assets?' + params + '&phone_export=true&record=' + ref.digest +
    (ref.covers ? '&filter=covers' : '')) as { asset?: Record<string, unknown>[]; phone_export?: string }

  const row = result?.asset?.[0]

  if (!row || result.asset?.length !== 1 || row.id !== ref.digest || row.sha256 !== ref.digest ||
    row.authorized !== true || row.revoked || row.business_id !== ref.business || row.topic_id !== ref.topic ||
    typeof row.name !== 'string' || !/^[^/\\\p{Cc}\p{Cf}]{1,220}\.(png|jpe?g|webp)$/iu.test(row.name)) {
    throw new UsbError(unavailable)
  }

  const consent = row.consent_revision

  if (consent !== undefined && (typeof consent !== 'string' || !/^[a-f0-9]{32}$/.test(consent))) {
    throw new UsbError(unavailable)
  }

  const binding = result.phone_export

  if (typeof binding !== 'string' || !/^[a-f0-9]{64}$/.test(binding)) {
    throw new UsbError('无法核对手机导出授权，请更新本机服务后重试。')
  }

  return { name: row.name, params, consent, binding }
}

export async function copyHistory(ctx: LocalAssets, asset: PhoneAsset, serial?: string): Promise<UsbReply> {
  await workspace(ctx, asset)
  await metadata(ctx, asset)

  return { kind: 'copies', copies: ctx.registry.history(ctx.profile, serial, asset) }
}

type Grant = Awaited<ReturnType<typeof metadata>>

function sameGrant(expected: Grant, current: Grant) {
  if (expected.name !== current.name || expected.binding !== current.binding || expected.consent !== current.consent) {
    throw new UsbError(unavailable)
  }
}

async function readAsset(ctx: Transfer, ref: PhoneAsset, expected?: Grant) {
  const row = await metadata(ctx, ref)

  if (expected) { sameGrant(expected, row) }
  const data = await get(ctx, 'assets/' + ref.digest + '?' + row.params) as { name?: string; data?: string }

  if (data?.name !== row.name || typeof data.data !== 'string' || data.data.length > Math.ceil(max / 3) * 4) {
    throw new UsbError(unavailable)
  }

  const bytes = Buffer.from(data.data, 'base64')
  const suffix = row.name.split('.').at(-1)!.toLowerCase()

  if (!bytes.length || bytes.length > max || createHash('sha256').update(bytes).digest('hex') !== ref.digest ||
      !matchesImage(bytes, suffix)) {
    bytes.fill(0)
    throw new UsbError(unavailable)
  }

  return { bytes, grant: row, suffix }
}

function matchesImage(bytes: Buffer, suffix: string) {
  if (suffix === 'png') { return bytes.subarray(0, 8).toString('hex') === '89504e470d0a1a0a' }

  if (suffix === 'webp') {
    return bytes.toString('latin1', 0, 4) === 'RIFF' && bytes.toString('latin1', 8, 12) === 'WEBP'
  }

  return bytes.subarray(0, 3).toString('hex') === 'ffd8ff'
}

// The only variable tokens are a fresh UUID, a checked enum, a byte count and a SHA-256 hex digest.
// Never overwrite a directory or recursively remove files. Only our partial file is disposable.
export function phoneFiles(run: Run) {
  return {
    async write(device: UsbTransport, signal: AbortSignal, copy: PhoneCopy, bytes: Buffer) {
      const folder = 'Operations-' + copy.id

      const script = [
        'cd /sdcard/Download && mkdir ' + folder + ' && cd ' + folder + ' || exit 1',
        'set -C',
        'cat > .part || exit 1',
        'trap "rm -f .part" EXIT',
        'test "$(wc -c < .part)" -eq ' + bytes.length + ' || exit 1',
        'set -- $(sha256sum .part)',
        'test "$1" = ' + copy.digest + ' || exit 1',
        'mv -n .part image.' + copy.suffix + ' && test ! -e .part || exit 1',
        'trap - EXIT',
        'echo saved'
      ].join('; ')

      const result = await run(['-t', device.transport, 'shell', '-T', script], signal, 512, bytes)

      if (result.toString().trim() !== 'saved') { throw new UsbError(uncertain) }
    },
    async probe(device: UsbTransport, signal: AbortSignal, copy: PhoneCopy) {
      const folder = 'Operations-' + copy.id

      const script = [
        'cd /sdcard/Download && test -r . || exit 1',
        'if test ! -e ' + folder + '; then echo missing; exit 0; fi',
        'test ! -L ' + folder + ' && cd ' + folder + ' || exit 1',
        'test ! -e .part && test ! -L image.' + copy.suffix + ' && test -f image.' + copy.suffix + ' || exit 1',
        'set -- $(sha256sum image.' + copy.suffix + ')',
        'echo "$1"'
      ].join('; ')

      const result = await run(['-t', device.transport, 'exec-out', 'sh', '-c', script], signal, 512)
      const value = result.toString().trim()

      if (value === 'missing') { return 'missing' }

      if (/^[a-f0-9]{64}$/.test(value) && value !== copy.digest) { throw new ChangedFile(uncertain) }

      if (value !== copy.digest) { throw new UsbError(uncertain) }

      return 'saved'
    }
  }
}

type Screen = Awaited<ReturnType<Transfer['adb']['screen']>>

interface Review {
  initial: Screen
  grant: Grant
  asset: PhoneAsset
  existing: boolean
}

async function checkDevice(ctx: Transfer, initial?: Screen) {
  const { adb, device, signal, phone } = ctx
  const current = await adb.screen(device, signal)

  if (initial && (current.windowId !== initial.windowId || current.packageName !== initial.packageName)) {
    throw new UsbError('手机前台窗口已变化，请重新核对。')
  }

  if (await adb.inspect(device, signal) !== phone.apiLevel) { throw new UsbError(unavailable) }
  ctx.check()

  return current
}

async function verify(ctx: Transfer, copy: PhoneCopy, review?: Review): Promise<UsbReply> {
  const { adb, device, registry, signal, phone, profile } = ctx
  const current = await checkDevice(ctx, review?.initial)

  const status = await adb.files.probe(device, signal, copy).catch(error => {
    if (review?.existing && error instanceof ChangedFile) { return 'changed' as const }
    throw error
  })

  await checkDevice(ctx, current)

  // An interrupted write may be reconciled after revocation, but an in-flight
  // review must not overwrite the last known receipt after its grant changed.
  if (review) { sameGrant(review.grant, await metadata(ctx, review.asset)) }

  if (review && !review.existing && status === 'missing') { throw new UsbError(uncertain) }
  ctx.check()
  const channel = device.wifi ? 'wifi' : 'usb'

  if (review?.existing) {
    registry.rechecked(profile, device.serial, review.asset, copy, status, channel)

    return { kind: 'transfer', phone, status: status === 'saved' ? 'reused' : status, location: locationOf(copy) }
  }

  registry.finishCopy(profile, device.serial, copy, status, channel)
  delete phone.pending

  return { kind: 'transfer', phone, status, location: locationOf(copy) }
}

async function recheck(ctx: Transfer, asset: PhoneAsset, copy: PhoneCopy): Promise<UsbReply> {
  const { phone, device, signal, adb, confirmExport } = ctx

  if (!confirmExport || phone.apiLevel < 30) { throw new UsbError(unavailable) }
  const scope = await workspace(ctx, asset)
  const grant = await metadata(ctx, asset)
  const initial = await adb.screen(device, signal)
  const location = locationOf(copy)
  ctx.check()

  if (!await confirmExport({ workspace: scope.label, name: grant.name, phone: phone.name, location,
    digest: asset.digest, existing: true }, signal)) { return { kind: 'transfer', phone, status: 'cancelled', location } }

  const current = await workspace(ctx, asset)

  if (scope.epoch !== current.epoch || scope.label !== current.label) { throw new UsbError(unavailable) }
  sameGrant(grant, await metadata(ctx, asset))

  return verify(ctx, copy, { grant, initial, asset, existing: true })
}

async function send(ctx: Transfer, asset: PhoneAsset): Promise<UsbReply> {
  const { phone, device, signal, registry, profile, adb, confirmExport } = ctx

  if (!confirmExport || phone.apiLevel < 30) { throw new UsbError('导出需要 Android 11 或更高版本。') }
  const initial = await adb.screen(device, signal)
  const scope = await workspace(ctx, asset)
  const preview = await readAsset(ctx, asset)
  const copy = { id: randomUUID(), digest: asset.digest, suffix: preview.suffix }
  const location = locationOf(copy)

  const info = { workspace: scope.label, name: preview.grant.name, phone: phone.name, location,
    size: preview.bytes.length, digest: copy.digest, existing: false }

  preview.bytes.fill(0)
  ctx.check()

  if (!await confirmExport(info, signal)) { return { kind: 'transfer', phone, status: 'cancelled', location } }
  ctx.check()
  const { bytes, grant } = await readAsset(ctx, asset, preview.grant)

  try {
    const current = await workspace(ctx, asset)

    if (scope.epoch !== current.epoch || scope.label !== current.label) { throw new UsbError(unavailable) }
    sameGrant(grant, await metadata(ctx, asset))
    await checkDevice(ctx, initial)
    ctx.check()
    registry.beginCopy(profile, device.serial, copy, asset, device.wifi ? 'wifi' : 'usb')
    phone.pending = location
    await adb.files.write(device, signal, copy, bytes)
    ctx.check()

    return await verify(ctx, copy, { grant, initial, asset, existing: false })
  } finally { bytes.fill(0) }
}

export async function transferAsset(ctx: Transfer, action: CopyAction | 'verify', asset?: PhoneAsset): Promise<UsbReply> {
  const pending = ctx.registry.pendingCopy(ctx.profile, ctx.device.serial)

  try {
    if (action === 'copies' && asset) { return await copyHistory(ctx, asset, ctx.device.serial) }

    if (action === 'verify' && pending && !asset) { return await verify(ctx, pending) }

    if (asset && !pending) {
      const prior = ctx.registry.existing(ctx.profile, ctx.device.serial, asset)

      if (prior) { return await recheck(ctx, asset, prior) }

      if (action === 'export') { return await send(ctx, asset) }
      throw new UsbError('原副本记录已变化，未发送图片，请刷新。')
    }
  } catch (error) {
    if (ctx.phone.pending) { throw new UsbError(uncertain) }

    if (error instanceof UsbError) { throw error }
    throw new UsbError(unavailable)
  }

  throw new UsbError(pending ? uncertain : '没有待核对的传输记录。')
}
