import { randomUUID } from 'node:crypto'

import { usbAdb, UsbError, type UsbTransport } from './android-usb-adb'
import type { UsbChoice, UsbPhone, UsbReply, UsbRequest } from './android-usb-types'

interface Selection {
  device: UsbTransport
  choice: UsbChoice
}

interface Session {
  profile: string
  expires: number
  choices: Selection[]
  selected?: Selection
  phone?: UsbPhone
  pending?: AbortController
}

export interface UsbCaller {
  id: number
  current: () => boolean
  confirm: (name: string, signal: AbortSignal, packageName?: string) => Promise<boolean>
}

const invalid = '手机连接已失效，请重新检查 USB。'
const denied = '仅当前本地桌面窗口可操作手机。'

export function usbRequest(value: unknown): UsbRequest | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) { return null }
  const body = value as Record<string, unknown>
  const { action, profile, connectionId, ticket } = body

  if (connectionId !== 'local' || typeof profile !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(profile)) { return null }

  if (action === 'list' && Object.keys(body).length === 3) { return { action, profile, connectionId } }

  if (action !== 'open' && action !== 'check' && action !== 'frame' && action !== 'close') { return null }

  if (Object.keys(body).length !== 4 || typeof ticket !== 'string' || !/^[a-f0-9-]{36}$/.test(ticket)) { return null }

  return { action, profile, connectionId, ticket }
}

export function createUsbSession(adb = usbAdb(), now: () => number = Date.now) {
  const sessions = new Map<number, Session>()
  const recent = new Map<number, number[]>()

  function revoke(id: number) {
    const prior = sessions.get(id)
    sessions.delete(id)
    prior?.pending?.abort()
  }

  function expire() {
    const time = now()

    for (const [id, session] of sessions) {
      if (time >= session.expires) { revoke(id) }
    }

    for (const [id, calls] of recent) {
      if (calls.at(-1)! <= time - 10000) { recent.delete(id) }
    }
  }

  function busy(serial: string, id: number) {
    for (const [other, session] of sessions) {
      if (other !== id && session.selected?.device.serial === serial) { return true }
    }

    return false
  }

  function check(caller: UsbCaller, session: Session) {
    if (sessions.get(caller.id) !== session || now() >= session.expires || !caller.current()) {
      throw new UsbError(invalid)
    }
  }

  async function list(caller: UsbCaller, session: Session, signal: AbortSignal): Promise<UsbReply> {
    const devices = await adb.devices(signal)
    check(caller, session)
    session.choices = devices.slice(0, 16).map((device, index) => {
      const occupied = busy(device.serial, caller.id)

      const choice: UsbChoice = {
        ticket: randomUUID(),
        name: occupied ? '设备不可用' : `USB ${index + 1} · ${device.model}`,
        state: occupied ? 'occupied' : device.state
      }

      return { device, choice }
    })

    return { kind: 'devices', devices: session.choices.map(item => item.choice) }
  }

  async function connect(caller: UsbCaller, session: Session, ticket: string, signal: AbortSignal): Promise<UsbReply> {
    const selected = session.choices.find(row => row.choice.ticket === ticket)

    if (!selected || selected.choice.state !== 'device' || busy(selected.device.serial, caller.id)) {
      throw new UsbError('所选 USB 设备不可用，请刷新。')
    }

    // Reserve before awaiting the native prompt so simultaneous windows cannot both claim.
    session.selected = selected
    session.choices = []

    if (!await caller.confirm(selected.choice.name, signal)) {
      if (sessions.get(caller.id) === session) { revoke(caller.id) }

      return { kind: 'closed' }
    }

    check(caller, session)
    const apiLevel = await adb.inspect(selected.device, signal)
    check(caller, session)
    session.phone = { name: selected.choice.name, ticket, apiLevel }

    return { kind: 'connected', phone: session.phone }
  }

  async function perform(caller: UsbCaller, request: UsbRequest, session: Session, signal: AbortSignal): Promise<UsbReply> {
    if (request.action === 'list') { return list(caller, session, signal) }

    if (request.action === 'open') { return connect(caller, session, request.ticket!, signal) }
    const { phone, selected } = session

    if (!phone || !selected || phone.ticket !== request.ticket) { throw new UsbError(invalid) }

    if (request.action === 'check') {
      await adb.validate(selected.device, signal)
    } else {
      const frame = await adb.preview(selected.device, signal, async app => {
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

  async function invoke(caller: UsbCaller, request: UsbRequest): Promise<UsbReply> {
    expire()

    if (!caller.current()) { return { kind: 'error', message: denied } }
    const old = sessions.get(caller.id)

    if (request.action === 'close') {
      if (old?.profile === request.profile && old.selected?.choice.ticket === request.ticket) { revoke(caller.id) }

      return { kind: 'closed' }
    }

    if (old?.pending || (old?.selected && request.ticket !== old.selected.choice.ticket)) {
      return { kind: 'error', message: '手机正在使用中，请先断开当前连接。' }
    }

    const calls = (recent.get(caller.id) ?? []).filter(time => time > now() - 10000)

    if (calls.length >= 10) { return { kind: 'error', message: '操作过于频繁，请稍后重试。' } }
    recent.set(caller.id, [...calls, now()])

    const session: Session | undefined = request.action === 'list'
      ? { profile: request.profile, expires: now() + 60000, choices: [] }
      : old

    if (!session || session.profile !== request.profile) { return { kind: 'error', message: invalid } }
    const pending = new AbortController()
    session.pending = pending
    sessions.set(caller.id, session)

    const timer = setTimeout(() => {
      if (sessions.get(caller.id) === session && session.pending === pending) { revoke(caller.id) }
    }, 45000)

    try {
      const result = await perform(caller, request, session, pending.signal)

      if (result.kind !== 'closed') { check(caller, session) }
      session.expires = now() + (session.phone ? 30000 : 60000)

      return result
    } catch (error) {
      if (sessions.get(caller.id) === session) { revoke(caller.id) }

      return { kind: 'error', message: error instanceof UsbError ? error.message : invalid }
    } finally {
      clearTimeout(timer)
      session.pending = undefined
    }
  }

  return { invoke, revoke, expire, reset: () => { for (const id of sessions.keys()) { revoke(id) } } }
}
