import { createHash, randomUUID } from 'node:crypto'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { androidBindings } from './android-bindings'
import { type Run, usbAdb } from './android-usb-adb'
import { createUsbSession, usbRequest } from './android-usb-session'
import type { UsbRequest } from './android-usb-types'

const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const digest = createHash('sha256').update(Buffer.from(png, 'base64')).digest('hex')
const asset = { business: 'a'.repeat(32), topic: 'b'.repeat(32), digest, covers: false }
const row = { id: digest, sha256: digest, name: '海边.png', business_id: asset.business, topic_id: asset.topic, authorized: true }
const dirs: string[] = []

afterEach(() => {
  for (const dir of dirs.splice(0)) { rmSync(dir, { recursive: true, force: true }) }
})

function fixture() {
  const dir = mkdtempSync(path.join(tmpdir(), 'phone-export-'))
  dirs.push(dir)
  const file = path.join(dir, 'bindings.json')

  const state = { row: { ...row }, png, locked: false, serial: 'phone01', result: digest, fail: false, writes: 0, probes: 0,
    hold: undefined as Promise<void> | undefined, binding: 'e'.repeat(64) as string | undefined,
    onMetadata: undefined as (() => void) | undefined, onProbe: undefined as (() => void) | undefined,
    windowId: 'ab', bodies: 0 }

  const approve = vi.fn(async (_info: { existing: boolean; location: string }) => true)

  const catalog = { current_business_id: asset.business, run_epoch: 1,
    businesses: [{ id: asset.business, paused: 0, archived: 0, name: '业务' }],
    topics: [{ id: asset.topic, business_id: asset.business, archived: 0, name: '主题' }] }

  const load = vi.fn(async (request: { path: string }, connection: string) => {
    expect(connection).toBe('local')
    const url = new URL(request.path, 'https://fixture.invalid')

    if (url.pathname === '/api/plugins/operations/workspaces') { return catalog }
    expect(url.searchParams.get('business_id')).toBe(asset.business)
    expect(url.searchParams.get('topic_id')).toBe(asset.topic)

    if (url.pathname === '/api/plugins/operations/library/assets' && url.searchParams.get('record') === digest) {
      expect(url.searchParams.get('phone_export')).toBe('true')
      state.onMetadata?.()

      return { asset: [state.row], phone_export: state.binding }
    }

    if (url.pathname === '/api/plugins/operations/assets/' + digest) {
      state.bodies++

      return { name: row.name, data: state.png }
    }

    throw new Error('unexpected path')
  })

  let sent: Buffer | undefined

  const run: Run = async (args, _signal, _max, input) => {
    const cmd = args.join(' ')

    if (cmd === 'devices -l') { return Buffer.from(state.serial + ' device usb:2 transport_id:4') }

    if (cmd === '-t 4 exec-out getprop ro.serialno') { return Buffer.from(state.serial) }

    if (cmd === '-t 4 exec-out getprop ro.build.version.sdk') { return Buffer.from('35') }

    if (cmd === '-t 4 exec-out dumpsys power') { return Buffer.from('mWakefulness=Awake') }

    if (cmd === '-t 4 exec-out dumpsys window policy') {
      return Buffer.from('KeyguardServiceDelegate\n showing=' + state.locked + '\n inputRestricted=false')
    }

    if (cmd === '-t 4 exec-out dumpsys window displays') {
      return Buffer.from('mCurrentFocus=Window{' + state.windowId + ' u0 org.demo/.A}\nmFocusedApp=ActivityRecord{aa u0 org.demo/.A t1}')
    }

    if (cmd.startsWith('-t 4 shell -T ') && input) {
      expect(input.toString('base64')).toBe(png)
      expect(cmd).not.toContain(row.name)
      expect(cmd).toContain('/sdcard/Download')
      sent = input
      state.writes++

      if (state.hold) { await state.hold }

      if (state.fail) { throw new Error('lost acknowledgement') }

      return Buffer.from('saved')
    }

    if (cmd.startsWith('-t 4 exec-out sh -c ') && !input) {
      state.probes++
      state.onProbe?.()

      return Buffer.from(state.result)
    }

    throw new Error('unexpected command')
  }

  async function connect(profile = 'shop', manager = createUsbSession(usbAdb(run), Date.now, androidBindings(() => file)), wifi = false) {
    const caller = { id: wifi ? 2 : 1, current: () => true, authorize: async () => true,
      confirm: async () => true, confirmExport: approve, dispatch: load }

    const invoke = (action: UsbRequest['action'], ticket?: string) => manager.invoke(caller, {
      action, ticket, connectionId: 'local', profile, ...(['export', 'copies', 'recheckCopy'].includes(action) ? { asset } : {})
    })

    const list = await invoke(wifi ? 'wifi' : 'list')

    if (list.kind !== 'devices') { throw new Error('no phone') }
    const ticket = list.devices[0].ticket
    const opened = await invoke('open', ticket)

    if (opened.kind !== 'connected') { throw new Error('not connected') }

    return { phone: opened.phone, send: () => invoke('export', ticket), verify: () => invoke('verify', ticket),
      history: () => invoke('copies', ticket), check: () => invoke('recheckCopy', ticket), stop: () => invoke('close', ticket) }
  }

  return { state, file, approve, connect, load, catalog, run, sent: () => sent }
}

it('ignores a late USB response after the same phone reconciles over Wi-Fi in another window', async () => {
  const { state, file, connect, run } = fixture()
  const registry = androidBindings(() => file)
  const guid = 'adb-phone01-ABC123'
  registry.bind('shop', state.serial, guid, registry.revision())
  let unplugged = false

  const wire: Run = async (args, signal, limit, bytes) => {
    if (!unplugged) { return run(args, signal, limit, bytes) }

    if (args.join(' ') === 'devices -l') { return Buffer.from(guid + '._adb-tls-connect._tcp device transport_id:9') }

    if (args.join(' ') === 'mdns services') { return Buffer.from(guid + ' _adb-tls-connect._tcp 192.168.42.11:39111') }
    expect(args.slice(0, 2)).toEqual(['-t', '9'])

    return run(['-t', '4', ...args.slice(2)], signal, limit, bytes)
  }

  const manager = createUsbSession(usbAdb(wire, () => [{ address: '192.168.42.9', netmask: '255.255.255.0' }]), Date.now, registry)
  const cable = await connect('shop', manager)
  let release!: () => void
  state.hold = new Promise(resolve => { release = resolve })
  const delayed = cable.send()
  await vi.waitFor(() => expect(state.writes).toBe(1))
  await cable.stop()
  unplugged = true
  const wifi = await connect('shop', manager, true)
  expect(wifi.phone.label).toBe(cable.phone.label)
  const pendingPath = wifi.phone.pending
  expect(pendingPath).toBeTruthy()
  state.result = 'missing'
  expect(await wifi.verify()).toMatchObject({ kind: 'transfer', status: 'writing', phone: { pending: pendingPath } })
  expect(await wifi.history()).toMatchObject({ copies: [{ current: true, status: 'pending' }] })
  state.result = digest
  expect(await wifi.verify()).toMatchObject({ status: 'saved' })
  const before = await wifi.history()
  expect(before).toMatchObject({ copies: [{ current: true, channel: 'wifi', status: 'saved' }] })
  release()
  expect(await delayed).toMatchObject({ kind: 'error' })
  expect(await wifi.history()).toEqual(before)
  expect(await wifi.check()).toMatchObject({ status: 'reused' })
  expect(state.writes).toBe(1)
})

it('accepts only a scoped digest and rejects caller supplied files, bytes and commands', () => {
  const request = { action: 'export', profile: 'shop', connectionId: 'local', ticket: randomUUID(), asset }
  expect(usbRequest(request)).toEqual(request)

  for (const extra of [{ path: '/tmp' }, { bytes: png }, { digest: '../' }, { business: ' ' }, { covers: 'no' }]) {
    expect(usbRequest({ ...request, asset: { ...asset, ...extra } })).toBeNull()
  }

  expect(usbRequest({ ...request, command: 'x' })).toBeNull()
  expect(usbRequest({ ...request, action: 'verify' })).toBeNull()
  expect(usbRequest({ ...request, action: 'copies', serial: 'phone02' })).toBeNull()
  expect(usbRequest({ ...request, action: 'copies', asset: { ...asset, path: 'Download' } })).toBeNull()
})

it('lists one result per phone for the selected profile without reading either device or image bytes', async () => {
  const { state, connect, load, file } = fixture()
  const a = await connect()
  expect(await a.send()).toMatchObject({ status: 'saved' })
  await a.stop()
  state.serial = 'phone02'
  const b = await connect()
  expect(b.phone.label).not.toBe(a.phone.label)
  load.mockClear()
  const history = await b.history()
  expect(history).toMatchObject({ kind: 'copies', copies: [{ label: a.phone.label, current: false, status: 'saved' }] })
  expect(state.probes).toBe(1)
  expect(load.mock.calls.some(([request]) => request.path.includes('/assets/'))).toBe(false)
  expect(JSON.stringify(history)).not.toMatch(/phone01|Download|digest|hardware/)
  expect(await b.send()).toMatchObject({ status: 'saved' })
  expect(await b.history()).toMatchObject({ copies: [{ label: b.phone.label, current: true }, { label: a.phone.label, current: false }] })
  expect(state.writes).toBe(2)
  await b.stop()
  expect(await (await connect('another')).history()).toEqual({ kind: 'copies', copies: [] })
  const registry = androidBindings(() => file)
  expect(registry.history('shop', state.serial, { ...asset, topic: 'c'.repeat(32) })).toEqual([])
  registry.retire('shop', 'renamed')
  expect(await (await connect()).history()).toEqual({ kind: 'copies', copies: [] })
})

it('rechecks a previous path and requires a new confirmation after a missing directory', async () => {
  const { state, connect, approve } = fixture()
  const a = await connect()
  await a.send()
  const original = approve.mock.calls[0][0].location
  await a.stop()
  const b = await connect()
  expect(await b.send()).toMatchObject({ status: 'reused', location: original })
  expect(approve.mock.calls[1][0]).toMatchObject({ existing: true, location: original })
  expect(state.writes).toBe(1)
  state.result = 'missing'
  expect(await b.send()).toMatchObject({ status: 'missing', location: original })
  expect(await b.history()).toMatchObject({ copies: [{ current: true, status: 'missing' }] })
  expect(state.writes).toBe(1)
  approve.mockResolvedValueOnce(false)
  expect(await b.send()).toMatchObject({ status: 'cancelled' })
  expect(state.writes).toBe(1)
  state.result = digest
  expect(await b.send()).toMatchObject({ status: 'saved' })
  expect(approve.mock.calls.at(-1)?.[0].existing).toBe(false)
  expect(approve.mock.calls.at(-1)?.[0].location).not.toBe(original)
  expect(state.writes).toBe(2)
})

it('does not overwrite a modified copy or expose its history after revocation', async () => {
  const { state, connect, load } = fixture()
  const first = await connect()
  await first.send()
  load.mockClear()
  state.result = 'd'.repeat(64)
  expect(await first.send()).toMatchObject({ status: 'changed' })
  expect(await first.history()).toMatchObject({ copies: [{ status: 'changed' }] })
  expect(await (await connect()).check()).toMatchObject({ status: 'changed' })
  expect(load.mock.calls.some(([request]) => request.path.includes('/assets/'))).toBe(false)
  state.row.authorized = false
  expect((await (await connect()).history()).kind).toBe('error')
  expect(state.writes).toBe(1)
})

it('never promotes a stale verification request into a write or opens an export dialog', async () => {
  const { state, connect, approve } = fixture()
  expect(await (await connect()).check()).toMatchObject({ kind: 'error', message: expect.stringContaining('未发送') })
  expect(approve).not.toHaveBeenCalled()
  expect(state.writes).toBe(0)
})

it('shows authorized library history without a connection ticket or device interaction', async () => {
  const { connect, load, file } = fixture()
  const original = await connect()
  await original.send()
  await original.stop()
  const run = vi.fn<Run>()
  const manager = createUsbSession(usbAdb(run), Date.now, androidBindings(() => file))
  const caller = { id: 4, current: () => true, confirm: vi.fn(), dispatch: load }
  const fields = { connectionId: 'local', profile: 'shop', action: 'copies', asset }
  const input = usbRequest(fields)
  expect(input).toEqual(fields)
  expect(await manager.invoke(caller, input!)).toMatchObject({ kind: 'copies',
    copies: [{ current: false, label: original.phone.label, status: 'saved' }] })
  expect(usbRequest({ ...fields, connectionId: 'remote' })).toBeNull()
  expect(usbRequest({ ...fields, action: 'export' })).toBeNull()
  expect(usbRequest({ ...fields, action: 'recheckCopy' })).toBeNull()
  expect(caller.confirm).not.toHaveBeenCalled()
  expect(run).not.toHaveBeenCalled()
})

it('a pending result on one phone does not become a saved result on another', async () => {
  const { state, connect } = fixture()
  const a = await connect()
  state.fail = true
  await a.send()
  state.serial = 'phone02'
  state.fail = false
  const b = await connect()
  expect(b.phone.pending).toBeUndefined()
  expect(await b.history()).toMatchObject({ copies: [{ label: a.phone.label, current: false, status: 'pending' }] })
  await b.send()
  state.serial = 'phone01'
  const original = await connect()
  await original.verify()
  expect(await original.history()).toMatchObject({ copies: [{ status: 'saved', current: true }, { status: 'saved', current: false }] })
  expect(state.writes).toBe(2)
})

it('pins local asset reads to the connection and profile and checks the final copy', async () => {
  const { state, connect, approve, sent, load, file } = fixture()
  const session = await connect()
  expect(await session.send()).toMatchObject({ kind: 'transfer', status: 'saved' })
  expect(approve).toHaveBeenCalledOnce()
  expect(state.writes).toBe(1)
  expect(load.mock.calls.every(args => args[0].path.includes('/api/plugins/operations/'))).toBe(true)
  expect(load).toHaveBeenCalledWith(expect.objectContaining({ profile: 'shop' }), 'local')
  expect(sent()?.every(byte => byte === 0)).toBe(true)
  const record = readFileSync(file, 'utf8')

  for (const secret of ['phone01', row.name, png, 'shop', digest]) { expect(record).not.toContain(secret) }
})

it.each(['cancel', 'revoked', 'renewed', 'otherTopic', 'wrongBytes', 'locked', 'replaced', 'closed', 'epoch', 'archive', 'pause'])('prevents transfer on %s during native review', async reason => {
  const { state, connect, approve, catalog } = fixture()
  const session = await connect()
  approve.mockImplementationOnce(async () => {
    if (reason === 'epoch') { catalog.run_epoch++ }

    if (reason === 'archive') { catalog.topics[0].archived = 1 }

    if (reason === 'pause') { catalog.businesses[0].paused = 1 }

    if (reason === 'revoked') { state.row.authorized = false }

    if (reason === 'renewed') { Object.assign(state.row, { consent_revision: 'd'.repeat(32) }) }

    if (reason === 'otherTopic') { state.row.topic_id = 'z'.repeat(32) }

    if (reason === 'wrongBytes') { state.png = png.slice(0, -8) }

    if (reason === 'locked') { state.locked = true }

    if (reason === 'replaced') { state.serial = 'different' }

    if (reason === 'closed') { await session.stop() }

    return reason !== 'cancel'
  })
  const reply = await session.send()
  expect(approve).toHaveBeenCalledOnce()
  expect(reply).toMatchObject(reason === 'cancel' ? { kind: 'transfer', status: 'cancelled' } : { kind: 'error' })
  expect(state.writes).toBe(0)
})

it('does not read the original bytes or open approval with a legacy unbound response', async () => {
  const { state, connect, approve } = fixture()
  state.binding = undefined
  const phone = await connect()
  expect((await phone.send()).kind).toBe('error')
  expect(approve).not.toHaveBeenCalled()
  expect(state.bodies).toBe(0)
  expect(state.writes).toBe(0)
})

it.each(['binding', 'lock', 'window', 'replacement'])('stops on %s during the last material check', async reason => {
  const { state, connect } = fixture()
  const phone = await connect()

  state.onMetadata = () => {
    if (state.bodies !== 2) { return }

    if (reason === 'binding') { state.binding = 'a'.repeat(64) }

    if (reason === 'lock') { state.locked = true }

    if (reason === 'window') { state.windowId = 'cd' }

    if (reason === 'replacement') { state.serial = 'other' }
  }

  expect((await phone.send()).kind).toBe('error')
  expect(state.writes).toBe(0)
  expect(state.probes).toBe(0)
})

it('retains the original pending marker if the account changes after writing and only probes on recovery', async () => {
  const { state, connect } = fixture()
  const phone = await connect()

  state.onProbe = () => { state.binding = 'a'.repeat(64) }
  expect(await phone.send()).toMatchObject({ kind: 'error', message: expect.stringContaining('待核对') })
  const next = await connect()
  expect(next.phone.pending).toBeTruthy()
  expect(await next.verify()).toMatchObject({ kind: 'transfer', status: 'saved' })
  expect(state.writes).toBe(1)
  expect(state.probes).toBe(2)
})

it('does not apply a stale missing result to a previous verified copy', async () => {
  const { state, connect } = fixture()
  const phone = await connect()
  expect(await phone.send()).toMatchObject({ kind: 'transfer', status: 'saved' })
  state.result = 'missing'

  state.onProbe = () => { state.binding = 'b'.repeat(64) }
  expect((await phone.check()).kind).toBe('error')
  const next = await connect()
  expect(await next.history()).toMatchObject({ copies: [{ status: 'saved' }] })
  expect(state.writes).toBe(1)
})

it('requires read-only reconciliation after a lost acknowledgement, even across restart', async () => {
  const { state, connect } = fixture()
  const session = await connect()
  state.fail = true
  expect((await session.send()).kind).toBe('error')
  expect(state.writes).toBe(1)
  expect((await connect('other')).phone.pending).toBeUndefined()
  const resumed = await connect()
  expect(resumed.phone.pending).toMatch(/^Download\/Operations-/)
  expect((await resumed.send()).kind).toBe('error')
  const retry = await connect()
  expect(await retry.verify()).toMatchObject({ kind: 'transfer', status: 'saved' })
  expect((await connect()).phone.pending).toBeUndefined()
  expect(state.writes).toBe(1)
})

it.each([['0'.repeat(64), 'changed'], ['partial', 'partial'], ['incomplete', 'incomplete']])(
  'keeps %s pending across restart until a conclusive read-only check', async (probe, status) => {
    const { state, connect, approve, load } = fixture()
    state.result = probe
    const initial = await connect()
    const response = await initial.send()
    expect(response).toMatchObject({ kind: 'transfer', status, phone: { pending: approve.mock.calls[0][0].location } })
    await initial.stop()
    load.mockClear()
    const current = await connect()
    const path = current.phone.pending
    expect(path).toBeTruthy()
    expect(await current.history()).toMatchObject({ copies: [{ status: 'pending', issue: status }] })
    load.mockClear()
    expect(await current.verify()).toMatchObject({ kind: 'transfer', status, location: path, phone: { pending: path } })
    expect(load).not.toHaveBeenCalled()
    expect(await current.history()).toMatchObject({ copies: [{ status: 'pending' }] })
    expect((await current.send()).kind).toBe('error')
    expect(approve).toHaveBeenCalledOnce()
    state.result = 'missing'
    expect(await (await connect()).verify()).toMatchObject({ kind: 'transfer', status: 'missing' })
    const final = await connect()
    expect(final.phone.pending).toBeUndefined()
    expect(await final.history()).toMatchObject({ copies: [{ status: 'missing' }] })
    expect(JSON.stringify(await final.history())).not.toContain('issue')
    expect(state.writes).toBe(1)
  })

it('keeps a missing directory pending on the write path until a separate read-only check', async () => {
  const { state, connect, approve } = fixture()
  state.result = 'missing'
  const phone = await connect()
  expect(await phone.send()).toMatchObject({ status: 'writing' })
  expect(phone.phone.pending).toBe(approve.mock.calls[0][0].location)
  expect(await phone.history()).toMatchObject({ copies: [{ status: 'pending' }] })
  expect(await phone.verify()).toMatchObject({ status: 'missing' })
  expect(phone.phone.pending).toBeUndefined()
  expect(approve).toHaveBeenCalledOnce()
  expect(state.writes).toBe(1)
})

it('does not downgrade a pending transfer on an unreadable or contradictory probe', async () => {
  const { state, connect } = fixture()
  state.fail = true
  expect((await (await connect()).send()).kind).toBe('error')

  for (const value of ['', 'partial\nmissing', 'missing\npermission denied']) {
    state.result = value
    expect((await (await connect()).verify()).kind).toBe('error')
  }

  const recovery = await connect()
  expect(recovery.phone.pending).toBeTruthy()
  state.result = digest
  expect(await recovery.verify()).toMatchObject({ status: 'saved' })
  expect(state.writes).toBe(1)
})

it.each(['incomplete', 'partial'])('keeps rechecking an existing %s copy instead of exporting again', async status => {
  const { state, connect, approve } = fixture()
  const phone = await connect()
  expect(await phone.send()).toMatchObject({ status: 'saved' })
  state.result = status
  expect(await phone.check()).toMatchObject({ status, location: approve.mock.calls[0][0].location })
  expect(await phone.history()).toMatchObject({ copies: [{ status: 'changed', issue: status }] })
  state.result = digest
  expect(await phone.send()).toMatchObject({ status: 'reused' })
  expect(JSON.stringify(await phone.history())).not.toContain('issue')
  expect(state.writes).toBe(1)
  expect(approve.mock.calls.map(([request]) => request.existing)).toEqual([false, true, true])
})
