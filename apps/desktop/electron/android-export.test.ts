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
  const state = { row: { ...row }, png, locked: false, serial: 'phone01', result: digest, fail: false, writes: 0 }
  const approve = vi.fn(async () => true)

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
      return { asset: [state.row] }
    }

    if (url.pathname === '/api/plugins/operations/assets/' + digest) { return { name: row.name, data: state.png } }
    throw new Error('unexpected path')
  })

  let sent: Buffer | undefined

  const run: Run = async (args, _signal, _max, input) => {
    const cmd = args.join(' ')

    if (cmd === 'devices -l') { return Buffer.from('phone01 device usb:2 transport_id:4') }

    if (cmd === '-t 4 exec-out getprop ro.serialno') { return Buffer.from(state.serial) }

    if (cmd === '-t 4 exec-out getprop ro.build.version.sdk') { return Buffer.from('35') }

    if (cmd === '-t 4 exec-out dumpsys power') { return Buffer.from('mWakefulness=Awake') }

    if (cmd === '-t 4 exec-out dumpsys window policy') {
      return Buffer.from('KeyguardServiceDelegate\n showing=' + state.locked + '\n inputRestricted=false')
    }

    if (cmd === '-t 4 exec-out dumpsys window displays') {
      return Buffer.from('mCurrentFocus=Window{ab u0 org.demo/.A}\nmFocusedApp=ActivityRecord{aa u0 org.demo/.A t1}')
    }

    if (cmd.startsWith('-t 4 shell -T ') && input) {
      expect(input.toString('base64')).toBe(png)
      expect(cmd).not.toContain(row.name)
      expect(cmd).toContain('/sdcard/Download')
      sent = input
      state.writes++

      if (state.fail) { throw new Error('lost acknowledgement') }

      return Buffer.from('saved')
    }

    if (cmd.startsWith('-t 4 exec-out sh -c ') && !input) { return Buffer.from(state.result) }
    throw new Error('unexpected command')
  }

  async function connect(profile = 'shop') {
    const manager = createUsbSession(usbAdb(run), Date.now, androidBindings(() => file))
    const caller = { id: 1, current: () => true, confirm: async () => true, confirmExport: approve, dispatch: load }

    const invoke = (action: UsbRequest['action'], ticket?: string) => manager.invoke(caller, {
      action, ticket, connectionId: 'local', profile, ...(action === 'export' ? { asset } : {})
    })

    const list = await invoke('list')

    if (list.kind !== 'devices') { throw new Error('no phone') }
    const ticket = list.devices[0].ticket
    const opened = await invoke('open', ticket)

    if (opened.kind !== 'connected') { throw new Error('not connected') }

    return { phone: opened.phone, send: () => invoke('export', ticket), verify: () => invoke('verify', ticket), stop: () => invoke('close', ticket) }
  }

  return { state, file, approve, connect, load, catalog, sent: () => sent }
}

it('accepts only a scoped digest and rejects caller supplied files, bytes and commands', () => {
  const request = { action: 'export', profile: 'shop', connectionId: 'local', ticket: randomUUID(), asset }
  expect(usbRequest(request)).toEqual(request)

  for (const extra of [{ path: '/tmp' }, { bytes: png }, { digest: '../' }, { business: ' ' }, { covers: 'no' }]) {
    expect(usbRequest({ ...request, asset: { ...asset, ...extra } })).toBeNull()
  }

  expect(usbRequest({ ...request, command: 'x' })).toBeNull()
  expect(usbRequest({ ...request, action: 'verify' })).toBeNull()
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

it.each(['cancel', 'revoked', 'otherTopic', 'wrongBytes', 'locked', 'replaced', 'closed', 'epoch', 'archive', 'pause'])('prevents transfer on %s during native review', async reason => {
  const { state, connect, approve, catalog } = fixture()
  const session = await connect()
  approve.mockImplementationOnce(async () => {
    if (reason === 'epoch') { catalog.run_epoch++ }

    if (reason === 'archive') { catalog.topics[0].archived = 1 }

    if (reason === 'pause') { catalog.businesses[0].paused = 1 }

    if (reason === 'revoked') { state.row.authorized = false }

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

it('keeps a mismatched file pending without deleting or overwriting it', async () => {
  const { state, connect } = fixture()
  state.result = '0'.repeat(64)
  expect((await (await connect()).send()).kind).toBe('error')
  expect((await connect()).phone.pending).toBeTruthy()
  expect((await (await connect()).verify()).kind).toBe('error')
  state.result = 'missing'
  expect(await (await connect()).verify()).toMatchObject({ kind: 'transfer', status: 'missing' })
  expect((await connect()).phone.pending).toBeUndefined()
  expect(state.writes).toBe(1)
})
