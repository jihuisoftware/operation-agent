import { randomUUID } from 'node:crypto'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { androidBindings } from './android-bindings'
import { type Run, usbAdb } from './android-usb-adb'
import { createUsbSession, usbRequest } from './android-usb-session'
import type { UsbAction, UsbReply } from './android-usb-types'
import { localAddress } from './android-wifi'

const temp = new Set<string>()
const network = [{ address: '192.168.42.9', netmask: '255.255.255.0' }]
const address = '192.168.42.11:35211'
const code = '035341'
const serial = 'CABLE787'
const guid = 'adb-' + serial + '-Abc987'
const service = guid + '._adb-tls-connect._tcp'
const listing = serial + ' device usb:1-5 model:Test transport_id:3'
const wireless = service + ' device product:synthetic transport_id:5'
const advertised = guid + ' _adb-tls-connect._tcp 192.168.42.11:39111'
const profile = 'local-fixture'
afterEach(() => {
  for (const dir of temp) { rmSync(dir, { recursive: true, force: true }) }
  temp.clear()
})

function fixture() {
  const dir = mkdtempSync(path.join(tmpdir(), 'android-binding-'))
  temp.add(dir)
  const file = path.join(dir, 'phones.json')
  const registry = androidBindings(() => file)

  const state = { allow: true, networks: network, listing, services: advertised, serial, api: '35',
    reply: `Enter pairing code: Successfully paired to ${address} [guid=${guid}]`, secret: undefined as Buffer | undefined }

  const commands: string[][] = []
  const paired = vi.fn(async () => state.reply)

  const run: Run = async (args, _signal, _max, input) => {
    commands.push(args)

    switch (args.join(' ')) {
      case 'devices -l': return Buffer.from(state.listing)

      case '-t 3 exec-out getprop ro.serialno':

      case '-t 5 exec-out getprop ro.serialno': return Buffer.from(state.serial)

      case '-t 5 exec-out getprop ro.build.version.sdk':

      case '-t 3 exec-out getprop ro.build.version.sdk': return Buffer.from(state.api)

      case 'mdns services': return Buffer.from(state.services)

      case 'connect ' + service:
        state.listing += '\n' + wireless

        return Buffer.from('connected')

      case 'pair ' + address:
        state.secret = input
        expect(input?.toString()).toBe(code + '\n')

        return Buffer.from(await paired())

      default: throw new Error('unexpected device operation')
    }
  }

  const adb = usbAdb(run, () => state.networks)
  const manager = createUsbSession(adb, Date.now, registry)
  const confirm = vi.fn(async () => state.allow)
  const authorize = vi.fn(async () => state.allow)

  const call = (action: UsbAction, ticket?: string, id = 1, owner = profile) =>
    manager.invoke({ id, current: () => true, confirm, authorize }, {
      action, connectionId: 'local', profile: owner, ticket, ...(action === 'pair' ? { address, code } : {})
    })

  return { state, file, call, registry, commands, confirm, authorize, paired, manager, adb }
}

it('does not issue a USB ticket from a scan started before the same device was forgotten', async () => {
  const { call, adb } = fixture()
  const [known] = choices(await call('pair', randomUUID()))
  const devices = await adb.devices(new AbortController().signal)
  let release!: () => void

  vi.spyOn(adb, 'devices').mockImplementationOnce(() => new Promise(resolve => {
    release = () => resolve(devices)
  }))
  const scan = call('list', undefined, 2)
  await call('forget', known.ticket)
  release()
  expect((await scan).kind).toBe('error')
  const [fresh] = choices(await call('list', undefined, 2))
  expect((await call('open', fresh.ticket, 2)).kind).toBe('connected')
})

it('keeps an unrelated USB discovery valid when another phone is forgotten', async () => {
  const { call, adb, state } = fixture()
  const [known] = choices(await call('pair', randomUUID()))
  state.listing = listing.replace(serial, 'SECONDDEVICE')
  const devices = await adb.devices(new AbortController().signal)
  let release!: () => void

  vi.spyOn(adb, 'devices').mockImplementationOnce(() => new Promise(resolve => {
    release = () => resolve(devices)
  }))
  const scan = call('list', undefined, 2)
  await call('forget', known.ticket)
  release()
  expect(choices(await scan)).toMatchObject([{ state: 'device' }])
})

it('never claims cleanup after cancellation and retires a summary even without any devices', async () => {
  const { call, state, registry, file, manager } = fixture()
  const [phone] = choices(await call('pair', randomUUID()))
  state.allow = false
  expect(await call('forget', phone.ticket)).toEqual({ kind: 'closed' })
  expect(registry.list(profile)).toHaveLength(1)
  expect(registry.lastCleanup(profile)).toBeUndefined()
  state.allow = true
  const [known] = choices(await call('wifi'))
  await call('forget', known.ticket)
  expect(registry.lastCleanup(profile)).toMatchObject({ copies: 0, held: false, pending: false, teaching: false })
  manager.retire(profile)
  expect(androidBindings(() => file).lastCleanup(profile)).toBeUndefined()
})

it('records only the owner’s cleanup counts and keeps outstanding checks and manual control after restart', async () => {
  const { call, registry, file, adb } = fixture()
  const [known] = choices(await call('pair', randomUUID()))
  const ref = { digest: 'a'.repeat(64), business: 'shop', topic: 'tea', covers: false }
  const copy = { id: randomUUID(), digest: ref.digest, suffix: 'png' }
  const pending = { ...copy, digest: 'b'.repeat(64), id: randomUUID() }
  const alias = registry.deviceAlias(profile, serial, 'site')

  registry.beginCopy(profile, serial, copy, ref, 'usb')
  registry.finishCopy(profile, serial, copy, 'saved', 'wifi')
  registry.beginCopy(profile, serial, pending, { ...ref, digest: pending.digest }, 'wifi')
  const hold = registry.pause(profile, serial)
  const forgotten = await call('forget', known.ticket)

  expect(forgotten).toMatchObject({
    kind: 'devices', devices: [],
    cleanup: { at: expect.any(Number), copies: 1, teaching: true, pending: true, held: true }
  })
  const result = JSON.stringify(forgotten)

  for (const secret of [serial, guid, alias, profile, ref.digest, hold, pending.id, registry.hardware(serial)]) {
    expect(result).not.toContain(secret)
  }

  const reopened = androidBindings(() => file)
  const manager = createUsbSession(adb, Date.now, reopened)

  const query = (owner: string) => manager.invoke({ id: 5, current: () => true, confirm: async () => true,
    authorize: async () => true }, { action: 'wifi', connectionId: 'local', profile: owner })

  expect(await query(profile)).toEqual(forgotten)
  expect(await query('other')).not.toHaveProperty('cleanup')
  expect(reopened.pendingCopy(profile, serial)?.id).toBe(pending.id)
  expect(reopened.controlId(profile, serial)).toBe(hold)
  expect(reopened.history(profile, serial, ref)).toEqual([])
  reopened.resume(profile, serial, hold)
  expect(reopened.lessonAliases(profile, serial, ['site'])).toEqual({})
  expect(reopened.deviceAlias('other', serial, 'site')).not.toBe(alias)
  manager.retire(profile, 'renamed')
  expect(await query(profile)).not.toHaveProperty('cleanup')
  expect(await query('renamed')).not.toHaveProperty('cleanup')
})

function choices(reply: UsbReply) {
  if (reply.kind !== 'devices') { throw new Error(JSON.stringify(reply)) }

  return reply.devices
}

it.each(['8.8.8.8:33333', '127.0.0.1:33333', '192.168.42.255:32500', '192.168.42.0:32500',
  '192.168.42.9:32500', '192.168.43.3:32500', '192.168.42.1:70000', '192.168.42.1:22',
  '192.168.42.2:33333:1', '192.168.42.1:33333\n', 'host.local:45000', '-H localhost'])(
  'rejects an unconfirmed or off-subnet endpoint %s', endpoint => {
    expect(localAddress(endpoint, network)).toBe(false)
  })

it('expires a retired profile across windows and restarts without transferring the phone', async () => {
  const { call, file, manager, registry } = fixture()
  const [phone] = choices(await call('pair', randomUUID()))
  registry.bind('another', 'S2', 'adb-S2-XYZ', registry.revision())
  expect((await call('open', phone.ticket)).kind).toBe('connected')
  const [stale] = choices(await call('wifi', undefined, 2))
  manager.retire('unrelated')
  expect((await call('check', phone.ticket)).kind).toBe('connected')
  manager.retire(profile)
  expect((await call('check', phone.ticket)).kind).toBe('error')
  expect((await call('open', stale.ticket, 2)).kind).toBe('error')
  const restored = androidBindings(() => file)
  expect(restored.list(profile)).toEqual([])
  expect(restored.list('another')).toHaveLength(1)
})

it('requires strictly shaped IPC and six digits', () => {
  const request = { action: 'pair', connectionId: 'local', ticket: randomUUID(), profile, address, code }
  expect(usbRequest(request)).toEqual(request)

  for (const invalid of [{ code: 35341 }, { code: '12345' }, { action: 'connect' }, { argv: ['connect'] },
    { connectionId: 'cloud' }, { ticket: undefined }, { address: 'x'.repeat(200) }]) {
    expect(usbRequest({ ...request, ...invalid })).toBeNull()
  }
})

it('persists only scoped digests and random IDs, with a revocable generation across restarts', async () => {
  const { state, file, call, registry, commands } = fixture()
  const [phone] = choices(await call('pair', randomUUID()))
  expect(phone.wireless).toBe(true)
  expect(state.secret?.every(byte => byte === 0)).toBe(true)
  expect(commands).toEqual([['pair', address]])
  const saved = readFileSync(file, 'utf8')
  expect(saved).not.toContain(phone.ticket)

  for (const raw of [JSON.stringify(code), serial, guid, address, profile]) {
    expect(saved).not.toContain(raw)
    expect(JSON.stringify(phone)).not.toContain(raw)
  }

  const [first] = registry.list(profile)
  expect(androidBindings(() => file).list(profile)).toEqual([first])
  expect(choices(await call('wifi', undefined, 2, 'other'))).toEqual([])
  expect(choices(await call('list', undefined, 2, 'other'))[0].state).toBe('occupied')
  const [again] = choices(await call('pair', randomUUID()))
  const [current] = registry.list(profile)
  expect(current.id).toBe(first.id)
  expect(current.generation).not.toBe(first.generation)
  expect(registry.current(first)).toBe(false)
  expect(choices(await call('forget', again.ticket))).toEqual([])
  expect(androidBindings(() => file).list(profile)).toEqual([])
})

it('does not pair when the native prompt is cancelled or an interface changes', async () => {
  const { call, state, commands, authorize } = fixture()
  state.allow = false
  expect((await call('pair', randomUUID())).kind).toBe('closed')
  authorize.mockImplementationOnce(async () => { state.networks = [];

 return true })
  expect((await call('pair', randomUUID())).kind).toBe('error')
  expect(commands).toEqual([])
})

it('keeps a cable connection exclusive when its owner scans and forgets the wireless alias', async () => {
  const { call, commands } = fixture()
  await call('pair', randomUUID())
  const [device] = choices(await call('list'))
  expect((await call('open', device.ticket)).kind).toBe('connected')
  const [alias] = choices(await call('wifi'))
  expect(alias.state).toBe('occupied')
  expect((await call('open', alias.ticket)).kind).toBe('error')
  expect(commands.some(args => args[0] === 'connect')).toBe(false)
  expect((await call('check', device.ticket)).kind).toBe('connected')
  const [current] = choices(await call('wifi'))
  expect(choices(await call('forget', current.ticket))).toEqual([])
  expect((await call('check', device.ticket)).kind).toBe('error')
})

it('serializes USB and Wi-Fi for one phone and revokes other windows immediately', async () => {
  const { call, commands } = fixture()
  const [wifi] = choices(await call('pair', randomUUID()))
  const [cable] = choices(await call('list', undefined, 2))
  expect((await call('open', cable.ticket, 2)).kind).toBe('connected')
  expect((await call('open', wifi.ticket)).kind).toBe('error')
  expect(commands.some(args => args[0] === 'connect')).toBe(false)
  await call('close', cable.ticket, 2)
  const [current] = choices(await call('wifi'))
  expect((await call('open', current.ticket)).kind).toBe('connected')
  expect(commands).toContainEqual(['connect', service])
  expect(choices(await call('list', undefined, 2))[0].state).toBe('occupied')
  const [linked] = choices(await call('wifi', undefined, 2))
  expect(choices(await call('forget', linked.ticket, 2))).toEqual([])
  expect((await call('check', current.ticket)).kind).toBe('error')
})

it.each(['other guid', 'usb only', 'duplicate', 'off subnet', 'legacy'])('does not dial an unmatched service: %s', async kind => {
  const { state, commands, call } = fixture()
  const [phone] = choices(await call('pair', randomUUID()))

  const outputs = { 'other guid': advertised.replace('Abc987', 'changed'), 'usb only': '',
    duplicate: advertised + '\n' + advertised, 'off subnet': advertised.replace('42.11', '43.11'),
    legacy: advertised.replace('_adb-tls-connect', '_adb') }

  state.services = outputs[kind as keyof typeof outputs]
  expect((await call('open', phone.ticket)).kind).toBe('error')
  expect(commands.some(args => args[0] === 'connect')).toBe(false)
})

it('rechecks the hardware after opening and will not silently migrate to another transport', async () => {
  const { state, call } = fixture()
  const [phone] = choices(await call('pair', randomUUID()))
  expect((await call('open', phone.ticket)).kind).toBe('connected')
  state.serial = 'REPLACED'
  expect((await call('check', phone.ticket)).kind).toBe('error')
  state.serial = serial
  expect((await call('check', phone.ticket)).kind).toBe('error')
  const [next] = choices(await call('wifi'))
  expect((await call('open', next.ticket)).kind).toBe('connected')
  state.listing = state.listing.replace('transport_id:5', 'transport_id:6')
  expect((await call('check', next.ticket)).kind).toBe('error')
})

it('cannot restore a removed binding from a late pairing reply', async () => {
  const { call, paired, state, registry } = fixture()
  const [known] = choices(await call('pair', randomUUID()))
  let release!: (value: string) => void
  paired.mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
  const pending = call('pair', randomUUID(), 2)
  await vi.waitFor(() => expect(paired).toHaveBeenCalledTimes(2))
  await call('forget', known.ticket)
  release(state.reply)
  expect((await pending).kind).toBe('error')
  expect(registry.list(profile)).toEqual([])
})

it('drops cancelled credentials and rejects unverified pairing results without exposing diagnostics', async () => {
  const { call, paired, state, registry } = fixture()
  paired.mockRejectedValueOnce(new Error('private ' + code + address))
  const result = await call('pair', randomUUID())
  expect(result.kind).toBe('error')
  expect(JSON.stringify(result)).not.toContain(code)
  expect(state.secret?.every(byte => byte === 0)).toBe(true)
  state.reply = state.reply.replace(address, '192.168.42.2:35211')
  expect((await call('pair', randomUUID())).kind).toBe('error')
  expect(registry.list(profile)).toEqual([])
})

it('does not silently replace unreadable ownership data', () => {
  const { file, registry } = fixture()
  writeFileSync(file, '{')
  expect(() => registry.list(profile)).toThrow()
  expect(readFileSync(file, 'utf8')).toBe('{')
})

it('drops an active wireless lease if its authenticated service moves to a new address', async () => {
  const { call, state } = fixture()
  const [phone] = choices(await call('pair', randomUUID()))
  expect((await call('open', phone.ticket)).kind).toBe('connected')
  state.services = advertised.replace('.11:', '.12:')
  expect((await call('check', phone.ticket)).kind).toBe('error')
  expect((await call('frame', phone.ticket)).kind).toBe('error')
})

it('refuses to select a cable when the phone reports a different hardware identity', async () => {
  const { call, state } = fixture()
  const [phone] = choices(await call('list'))
  state.serial = 'OTHER'
  expect((await call('open', phone.ticket)).kind).toBe('error')
})

it.each(['close', 'retire'])('does not save a pairing interrupted by %s', async action => {
  const { call, state, registry, paired, manager } = fixture()
  let finish!: (reply: string) => void
  paired.mockImplementationOnce(async () => new Promise(resolve => { finish = resolve }))
  const ticket = randomUUID()
  const pending = call('pair', ticket)
  await vi.waitFor(() => expect(paired).toHaveBeenCalledOnce())

  if (action === 'close') { await call('close', ticket) }
  else { manager.retire(profile) }

  finish(state.reply)
  expect((await pending).kind).toBe('error')
  expect(registry.list(profile)).toEqual([])
})

it('blocks other profiles from pairing over an existing binding', async () => {
  const { call, registry } = fixture()
  await call('pair', randomUUID())
  const [original] = registry.list(profile)
  expect((await call('pair', randomUUID(), 2, 'second')).kind).toBe('error')
  expect(registry.list('second')).toEqual([])
  expect(registry.current(original)).toBe(true)
})
