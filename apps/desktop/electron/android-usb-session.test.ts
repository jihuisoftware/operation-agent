import { expect, it, vi } from 'vitest'

import { usbAdb } from './android-usb-adb'
import { createUsbSession, usbRequest } from './android-usb-session'
import type { UsbAction, UsbReply } from './android-usb-types'

const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const listed = 'private123 device usb:1-4 product:red model:Test_Phone transport_id:7'
const app = 'org.example.demo'
const focus = (id: string) => `mCurrentFocus=Window{${id} u0 ${app}/.MainActivity}\n mFocusedApp=ActivityRecord{ac u0 ${app}/.MainActivity t1}`

function fixture() {
  const state = { listing: listed, power: 'mWakefulness=Awake', policy: 'KeyguardServiceDelegate\n showing=false\n inputRestricted=false\n dreaming=false', screen: focus('aa'),
    foreground: true, allow: true, now: 100, serial: 'private123' }

  const frame = Buffer.from(png, 'base64')
  const capture = vi.fn(async () => frame)

  const run = vi.fn(async (args: string[]): Promise<Buffer> => {
    switch (args.join(' ')) {
      case 'devices -l': return Buffer.from('List of devices attached\n' + state.listing + '\n')

      case '-d get-serialno': return Buffer.from(state.serial)

      case '-t 7 exec-out getprop ro.serialno': return Buffer.from(state.serial)

      case '-t 8 exec-out getprop ro.serialno': return Buffer.from('second456')

      case '-t 8 exec-out getprop ro.build.version.sdk': return Buffer.from('31\n')

      case '-t 7 exec-out getprop ro.build.version.sdk': return Buffer.from('35\n')

      case '-t 7 exec-out dumpsys power': return Buffer.from(state.power)

      case '-t 7 exec-out dumpsys window policy': return Buffer.from(state.policy)

      case '-t 7 exec-out dumpsys window displays': return Buffer.from(state.screen)

      case '-t 7 exec-out screencap -p': return capture()

      default: throw new Error('unapproved command')
    }
  })

  const manager = createUsbSession(usbAdb(run), () => state.now)
  const confirm = vi.fn(async (_name: string, _signal: AbortSignal, _package?: string) => state.allow)

  const invoke = (action: UsbAction, ticket?: string, id = 1, profile = 'shop') =>
    manager.invoke({ id, confirm, current: () => state.foreground }, { action, ticket, profile, connectionId: 'local' })

  const list = async (id = 1, profile = 'shop') => {
    const reply = await invoke('list', undefined, id, profile)

    if (reply.kind !== 'devices') { throw new Error('expected device list') }

    return reply.devices
  }

  const connect = async () => {
    const [device] = await list()
    const result = await invoke('open', device.ticket)
    expect(result.kind).toBe('connected')

    return device.ticket
  }

  return { manager, state, run, invoke, confirm, capture, list, connect, frame }
}

const second = 'second456 device usb:1-5 product:blue model:Other_Phone transport_id:8'

async function connectedPair() {
  const env = fixture()
  env.state.listing += '\n' + second
  const first = await env.connect()
  const [occupied, free] = await env.list()
  expect(occupied).toMatchObject({ state: 'occupied', name: '设备不可用' })
  expect((await env.invoke('open', free.ticket))).toMatchObject({ kind: 'connected', phone: { apiLevel: 31 } })

  return { ...env, first, other: free.ticket }
}

it('routes two phones in one window and releases only the disconnected transport', async () => {
  const { first, other, state, invoke, list } = await connectedPair()
  expect((await list(2, 'different')).map(row => row.state)).toEqual(['occupied', 'occupied'])
  expect((await invoke('check', other, 2)).kind).toBe('error')
  expect((await invoke('check', first))).toMatchObject({ kind: 'connected', phone: { ticket: first, apiLevel: 35 } })
  state.listing = second
  expect((await invoke('check', first)).kind).toBe('error')
  await invoke('close', first)
  expect((await invoke('check', other))).toMatchObject({ kind: 'connected', phone: { ticket: other } })
  state.listing = listed + '\n' + second
  expect((await list(2)).map(row => row.state)).toEqual(['device', 'occupied'])
})

it('allows the other device to renew during a capture and ignores a late failed frame', async () => {
  const { first, other, invoke, capture, frame } = await connectedPair()
  let finish!: () => void
  capture.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve(frame) }))
  const pending = invoke('frame', first)
  await vi.waitFor(() => expect(capture).toHaveBeenCalledOnce())
  expect((await invoke('check', other)).kind).toBe('connected')
  await invoke('close', first)
  finish()
  expect((await pending).kind).toBe('error')
  expect(frame.every(byte => byte === 0)).toBe(true)
  expect((await invoke('check', other)).kind).toBe('connected')
})

it('renews each phone without starving user actions and keeps the window-wide rate limit', async () => {
  const { invoke, other, first, state } = await connectedPair()

  for (const ticket of [other, first]) {
    expect((await invoke('check', ticket)).kind).toBe('connected')
  }

  state.now += 5000

  for (const ticket of [first, other]) {
    expect((await invoke('check', ticket)).kind).toBe('connected')
  }

  for (let n = 0; n < 6; n++) { expect((await invoke('list')).kind).toBe('devices') }
  expect(await invoke('check', first)).toMatchObject({ kind: 'error', retryAfterMs: 5000, message: expect.stringContaining('频繁') })
  state.now += 5000
  expect((await invoke('check', first)).kind).toBe('connected')
})

it('expires idle tickets independently and clears all tickets on owner change', async () => {
  const { manager, state, other, first, invoke, list } = await connectedPair()
  state.now += 20000
  expect((await invoke('check', other)).kind).toBe('connected')
  state.now += 11000
  manager.expire()
  expect((await invoke('check', first)).kind).toBe('error')
  expect((await invoke('check', other)).kind).toBe('connected')
  const [newFirst] = await list()
  expect((await invoke('open', newFirst.ticket)).kind).toBe('connected')
  manager.revoke(1)
  expect((await invoke('check', newFirst.ticket)).kind).toBe('error')
  expect((await invoke('check', other)).kind).toBe('error')
  expect((await list(2)).map(row => row.state)).toEqual(['device', 'device'])
})

it('only enumerates USB transports, binding a short lived opaque ticket to a window and profile', async () => {
  const { list, invoke, state, run } = fixture()
  state.listing += '\n192.168.1.7:5555 device transport_id:8\nemulator-5554 device transport_id:9\nother unauthorized usb:2 transport_id:12\nthird offline usb:3 transport_id:13'
  const choices = await list()
  expect(choices.map(row => row.state)).toEqual(['device', 'unauthorized', 'offline'])
  expect(JSON.stringify(choices)).not.toMatch(/private123|192\.168|transport_id|usb:1-4/)
  expect((await invoke('open', choices[0].ticket, 2)).kind).toBe('error')
  expect((await invoke('open', choices[0].ticket, 1, 'another')).kind).toBe('error')
  expect((await invoke('open', choices[1].ticket)).kind).toBe('error')
  expect(run).toHaveBeenCalledTimes(1)
})

it('requires positive single USB identification for libusb without a port marker', async () => {
  const { list, state } = fixture()
  state.listing = listed.replace('usb:1-4 ', '')
  state.serial = ''
  expect(await list()).toEqual([])
  state.serial = 'private123'
  expect(await list()).toHaveLength(1)
  state.listing += '\n' + state.listing
  expect(await list()).toEqual([])
})

it('reserves the device during confirmation and keeps another profile from seeing its model', async () => {
  const { confirm, list, invoke, state } = fixture()
  const [a] = await list()
  const [b] = await list(2, 'other')
  let approve!: (value: boolean) => void
  confirm.mockImplementationOnce(() => new Promise(resolve => { approve = resolve }))
  const pending = invoke('open', a.ticket)
  expect((await invoke('open', b.ticket, 2, 'other')).kind).toBe('error')
  expect((await list(2, 'other'))[0]).toMatchObject({ name: '设备不可用', state: 'occupied' })
  approve(true)
  expect((await pending).kind).toBe('connected')
  state.now += 31000
  expect((await invoke('check', a.ticket)).kind).toBe('error')
  expect((await list(2, 'other'))[0].state).toBe('device')
})

it('does not inspect or capture before the corresponding explicit confirmation', async () => {
  const { connect, list, invoke, capture, run, state, confirm, frame } = fixture()
  const [item] = await list()
  state.allow = false
  expect((await invoke('open', item.ticket)).kind).toBe('closed')
  expect(run).toHaveBeenCalledTimes(1)
  state.allow = true
  const ticket = await connect()
  state.allow = false
  expect((await invoke('frame', ticket)).kind).toBe('connected')
  expect(capture).not.toHaveBeenCalled()
  state.allow = true
  const result = await invoke('frame', ticket)
  expect(confirm).toHaveBeenLastCalledWith('USB 1 · Test Phone', expect.any(AbortSignal), app)
  expect(result).toMatchObject({ kind: 'frame', packageName: app, image: 'data:image/png;base64,' + png })
  expect(frame.every(byte => byte === 0)).toBe(true)
  expect(run.mock.calls.every(([args]) => !args.includes('shell'))).toBe(true)
})

it('recognizes the Android 11 ATD keyguard layout without relaxing the input gate', async () => {
  const { invoke, connect, state } = fixture()
  const ticket = await connect()
  state.policy = 'KeyguardServiceDelegate\n showing=false\n showingAndNotOccluded=false\n inputRestricted=false\n occluded=false\n dreaming=false'
  expect((await invoke('frame', ticket)).kind).toBe('frame')
})

it.each(['showing=true', '', 'showing=false\nshowing=true', 'showing=false',
  'KeyguardServiceDelegate\n showing=false\n showingAndNotOccluded=true\n inputRestricted=false',
  'KeyguardServiceDelegate\n showing=false\n showingAndNotOccluded=false\n inputRestricted=true',
  'KeyguardServiceDelegate\n showing=false\n inputRestricted=true',
  'KeyguardServiceDelegate\n showing=false\n inputRestricted=false\n dreaming=true'])('rejects unknown or locked keyguard state: %s', async policy => {
  const { invoke, connect, state, capture } = fixture()
  const ticket = await connect()
  state.policy = policy
  expect((await invoke('frame', ticket)).kind).toBe('error')
  expect(capture).not.toHaveBeenCalled()
})

it.each(['lock', 'window', 'replace', 'close', 'suspend', 'owner', 'malformed'])('discards the in-flight image on %s', async change => {
  const { invoke, connect, state, capture, frame, manager } = fixture()
  const ticket = await connect()
  capture.mockImplementationOnce(async () => {
    if (change === 'lock') { state.policy = 'showing=true' }

    if (change === 'window') { state.screen = focus('ab') }

    if (change === 'replace') { state.listing = listed.replace('id:7', 'id:8') }

    if (change === 'close') { await invoke('close', ticket) }

    if (change === 'suspend') { manager.reset() }

    if (change === 'owner') { state.foreground = false }

    if (change === 'malformed') { frame.writeUInt32BE(1000000, 16) }

    return frame
  })
  const reply = await invoke('frame', ticket)
  expect(reply.kind).toBe('error')
  expect(JSON.stringify(reply)).not.toMatch(/base64|private123|org.example/)
  expect(frame.every(byte => byte === 0)).toBe(true)
})

it('ignores delayed close from a previous session and refuses stale USB transport reuse', async () => {
  const { connect, invoke, state } = fixture()
  const old = await connect()
  await invoke('close', old)
  const next = await connect()
  await invoke('close', old)
  expect((await invoke('check', next)).kind).toBe('connected')
  state.listing = listed.replace('private123', 'different')
  expect((await invoke('check', next)).kind).toBe('error')
  state.listing = listed
  expect((await invoke('open', next)).kind).toBe('error')
})

it('rejects arbitrary commands, remote owners and unbounded inputs before dispatch', async () => {
  const body = { profile: 'shop', connectionId: 'local', action: 'list' }
  expect(usbRequest(body)).toEqual(body)

  for (const value of [{ command: 'input' }, { profile: '' }, { profile: 'a'.repeat(500) }, { action: 'shell' },
    { action: 'frame', ticket: '123' }, { connectionId: 'remote' }, { serial: 'direct' }]) {
    expect(usbRequest({ ...body, ...value })).toBeNull()
  }

  const { invoke, run } = fixture()
  let reply: UsbReply

  for (let i = 0; i < 10; i++) { await invoke('list') }
  reply = await invoke('list')
  expect(reply.kind).toBe('error')
  expect(run).toHaveBeenCalledTimes(10)
})

it.each(['inactive', 'mismatch', 'system', 'multiple', 'external'])('refuses an unconfirmed primary application (%s)', async mode => {
  const { invoke, connect, state, capture } = fixture()
  const ticket = await connect()

  if (mode === 'inactive') { state.power = 'mWakefulness=Asleep' }

  if (mode === 'mismatch') { state.screen = focus('ac').replace(app, 'other.app') }

  if (mode === 'system') { state.screen = focus('ac').replaceAll(app, 'com.android.systemui') }

  if (mode === 'multiple') { state.screen += '\nmCurrentFocus=null' }

  if (mode === 'external') { state.screen += '\nmTopFocusedDisplayId=1' }
  expect((await invoke('frame', ticket)).kind).toBe('error')
  expect(capture).not.toHaveBeenCalled()
})
