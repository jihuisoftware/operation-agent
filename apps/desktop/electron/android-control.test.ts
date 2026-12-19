import { randomUUID } from 'node:crypto'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { androidBindings } from './android-bindings'
import { createUsbSession, type UsbCaller, usbRequest } from './android-usb-session'
import type { UsbAction, UsbReply } from './android-usb-types'

const scope = { business: 'a'.repeat(32), topic: 'b'.repeat(32), account: 'c'.repeat(32), epoch: 9 }
const dirs: string[] = []

afterEach(() => {
  for (const dir of dirs.splice(0)) { rmSync(dir, { recursive: true, force: true }) }
})

function fixture() {
  const dir = mkdtempSync(path.join(tmpdir(), 'android-manual-'))
  dirs.push(dir)
  const file = path.join(dir, 'phones.json')
  const serial = 'fixture-hardware'
  const state = { result: 'held', windowId: 'a', allow: true, focused: true, locked: false, level: 35 }
  const preview = vi.fn(async (_device, _signal: AbortSignal) => ({ image: 'private', packageName: 'org.example' }))

  const screen = vi.fn(async () => {
    if (state.locked) { throw new Error('locked') }

    return { windowId: state.windowId, packageName: 'org.example' }
  })

  const adb = { devices: async () => [{ serial, port: '1', model: 'Test', state: 'device', transport: '15' }],
    inspect: async () => state.level, screen, preview, validate: async () => {} }

  const dispatch = vi.fn<NonNullable<UsbCaller['dispatch']>>(async request => ({
    state: request.body?.action === 'release' ? 'released' : state.result
  }))

  const confirmResume = vi.fn(async () => state.allow)
  const caller = { id: 2, current: () => state.focused, confirm: async () => true, dispatch, confirmResume }

  async function connect(profile = 'shop') {
    const manager = createUsbSession(adb as unknown as Parameters<typeof createUsbSession>[0], Date.now, androidBindings(() => file))

    const invoke = (action: UsbAction, ticket?: string) => manager.invoke(caller, {
      action, profile, connectionId: 'local', ticket, ...(action === 'pause' ? { scope } : {})
    })

    const list = await invoke('list')

    if (list.kind !== 'devices') { throw new Error('unexpected list') }
    const ticket = list.devices[0].ticket
    const opened = await invoke('open', ticket)

    return { invoke: (action: UsbAction) => invoke(action, ticket), opened, ticket, manager }
  }

  return { state, connect, dispatch, confirmResume, file, serial, preview, screen }
}

function controlOf(reply: UsbReply) {
  if (reply.kind !== 'connected') { throw new Error(JSON.stringify(reply)) }

  return reply.phone.control
}

it('accepts only a bounded scope for pause and ticket alone for resume', () => {
  const request = { action: 'pause', scope, connectionId: 'local', profile: 'shop', ticket: randomUUID() }
  expect(usbRequest(request)).toEqual(request)
  expect(usbRequest({ ...request, action: 'resume' })).toBeNull()

  for (const extra of [{ epoch: -1 }, { account: '' }, { worker: 'manual' }, { topic: ['a'] }, { epoch: 1.5 }]) {
    expect(usbRequest({ ...request, scope: { ...scope, ...extra } })).toBeNull()
  }
})

it('interrupts a pending capture, ignores late samples and preserves control after restart', async () => {
  const { connect, dispatch, preview, screen, file, serial } = fixture()
  const first = await connect()
  let finish!: () => void
  preview.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve({ image: 'late', packageName: 'org.example' }) }))
  const old = first.invoke('frame')
  await vi.waitFor(() => expect(preview).toHaveBeenCalledOnce())
  expect(controlOf(await first.invoke('pause'))).toBe('held')
  expect(preview.mock.calls[0][1].aborted).toBe(true)
  finish()
  expect((await old).kind).toBe('error')
  expect(controlOf(await first.invoke('check'))).toBe('held')
  expect(screen).not.toHaveBeenCalled()
  expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ method: 'POST', profile: 'shop',
    path: '/api/plugins/operations/workspaces/phone-control', body: { ...scope, action: 'pause', id: expect.any(String) } }), 'local')
  expect(JSON.stringify(dispatch.mock.calls)).not.toContain(serial)
  expect(readFileSync(file, 'utf8')).not.toContain(serial)
  await first.invoke('close')
  expect((await connect('other')).opened.kind).toBe('error')
  const next = await connect()
  expect(controlOf(next.opened)).toBe('held')
  expect((await next.invoke('frame')).kind).toBe('error')
  expect(preview).toHaveBeenCalledOnce()
  expect(screen).not.toHaveBeenCalled()
})

it('keeps only the lock on rename, without transferring a wireless authorization', async () => {
  const { connect, file, serial } = fixture()
  const first = await connect()
  await first.invoke('pause')
  const before = androidBindings(() => file)
  const id = before.controlId('shop', serial)
  before.bind('shop', serial, 'adb-synthetic-test', before.revision())
  before.retire('shop', 'renamed')
  const after = androidBindings(() => file)
  expect(after.list('shop')).toEqual([])
  expect(after.list('renamed')).toEqual([])
  expect(after.controlId('renamed', serial)).toBe(id)
  expect(after.owned('shop', serial)).toBe(false)
  expect(controlOf((await connect('renamed')).opened)).toBe('held')
})

it.each(['locked', 'changed', 'cancel', 'blur', 'update', 'busy'])('does not release or sample on %s', async reason => {
  const { state, connect, confirmResume, dispatch, preview } = fixture()
  const session = await connect()

  if (reason === 'busy') { state.result = 'waiting' }
  await session.invoke('pause')

  if (reason === 'locked') { state.locked = true }
  confirmResume.mockImplementationOnce(async () => {
    if (reason === 'changed') { state.windowId = 'next' }

    if (reason === 'blur') { state.focused = false }

    if (reason === 'update') { state.level++ }

    return reason !== 'cancel'
  })
  await session.invoke('resume')
  expect(dispatch.mock.calls.some(([request]) => request.body?.action === 'release')).toBe(false)
  state.focused = true
  expect(controlOf((await connect()).opened)).toBe(state.result)
  expect(preview).not.toHaveBeenCalled()
})

it('keeps an uncertain pause locally and requires fresh approval and a new ticket before reading', async () => {
  const { connect, dispatch, confirmResume } = fixture()
  const session = await connect()
  dispatch.mockRejectedValueOnce(new Error('timeout'))
  expect(controlOf(await session.invoke('pause'))).toBe('unconfirmed')
  expect(controlOf(await session.invoke('check'))).toBe('held')
  const resumed = await session.invoke('resume')
  expect(confirmResume).toHaveBeenCalledOnce()
  expect(resumed.kind).toBe('closed')
  expect((await session.invoke('frame')).kind).toBe('error')
  const current = await connect()
  expect(controlOf(current.opened)).toBeUndefined()
  expect((await current.invoke('frame')).kind).toBe('frame')
  expect(dispatch.mock.calls[0][0].body?.id).toBe(dispatch.mock.calls.at(-1)?.[0].body?.id)
})
