import { randomUUID } from 'node:crypto'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { androidBindings } from './android-bindings'
import { lab, type PhoneApp, phoneLessonReader } from './android-lesson-adb'
import { type Run, usbAdb } from './android-usb-adb'
import { createUsbSession, type UsbCaller, usbRequest } from './android-usb-session'
import type { PhoneLesson, UsbPhone } from './android-usb-types'

const file = '/data/app/~~abc==/org.operations.lessonlab-xyz==/base.apk'
const scope = { business: '1'.repeat(32), topic: '2'.repeat(32), account: '3'.repeat(32), epoch: 1 }
const site = 'manual-' + '4'.repeat(32)
const dirs: string[] = []
const app: PhoneApp = { package: lab, digest: 'd'.repeat(64), version: '1', installer: 'null' }
const device = { serial: 'demo', port: 'usb', model: 'Android', state: 'device' as const, transport: '9' }
const signal = new AbortController().signal

afterEach(() => {
  for (const dir of dirs.splice(0)) { rmSync(dir, { recursive: true, force: true }) }
})

it('accepts the exact API 30 package row while rejecting lookalikes, duplicate rows and shell metacharacters', async () => {
  const exact = 'package:' + file + '=' + lab + ' versionCode:1  installer=null'
  const output = vi.fn<Run>(async () => Buffer.from(exact))
  const reader = phoneLessonReader(output)
  output.mockResolvedValueOnce(Buffer.from(exact + '\n' + exact.replace(lab + ' version', lab + '.extra version')))
  output.mockResolvedValueOnce(Buffer.from(app.digest + '  ' + file))
  expect(await reader.identify(device, signal, lab)).toEqual(app)
  output.mockClear()

  for (const bad of [exact + '\n' + exact, exact.replace('~~abc', 'bad;cmd'), exact.replace('~~abc==', '..'),
    exact.replace('installer=null', 'installer=null other'), exact.replace(lab + ' version', lab + '2 version')]) {
    output.mockResolvedValueOnce(Buffer.from(bad))
    await expect(reader.identify(device, signal, lab)).rejects.toThrow()
  }

  expect(output.mock.calls.every(([args]) => args[3] === 'pm')).toBe(true)
})

it('rejects unsolicited data, malformed events and shell-like modes without returning raw bytes', async () => {
  const frame = Buffer.from('Row: 0 lesson=v1.alpha.sample.q0.item0.title0.' + randomUUID() + '\nSECRET')
  const run = vi.fn<Run>(async () => frame)
  const reader = phoneLessonReader(run)
  await expect(reader.observe(device, signal)).rejects.toThrow(/教学场/)
  expect(frame.every(n => n === 0)).toBe(true)
  await expect(reader.rehearse(device, signal, randomUUID(), 'title;send' as 'title')).rejects.toThrow()
  await expect(reader.rehearse(device, signal, 'raw', 'title')).rejects.toThrow()
  expect(run).toHaveBeenCalledOnce()
})

function fixture() {
  const dir = mkdtempSync(path.join(tmpdir(), 'lesson-host-'))
  dirs.push(dir)
  const filename = path.join(dir, 'phones.json')
  const registry = androidBindings(() => filename)
  const nonce = randomUUID()

  const state = { name: lab, digest: app.digest, version: '1', installer: 'null', app, account: 'alpha', nonce,
    stage: 'candidate', revision: 2, phase: 'armed', calls: 0, loss: false, stopped: false, window: 'bc', takeover: false }

  const run = vi.fn<Run>(async args => {
    const cmd = args.join(' ')
    const result = (value: string) => Buffer.from(value)

    if (cmd === 'devices -l') { return result('demo device usb:1 transport_id:9') }

    if (cmd === '-t 9 exec-out getprop ro.serialno') { return result('demo') }

    if (cmd === '-t 9 exec-out getprop ro.build.version.sdk') { return result('30') }

    if (cmd === '-t 9 exec-out dumpsys power') { return result('mWakefulness=Awake') }

    if (cmd === '-t 9 exec-out dumpsys window policy') { return result('KeyguardServiceDelegate\n showing=false\n inputRestricted=false') }

    if (cmd === '-t 9 exec-out dumpsys window displays') {
      return result('mCurrentFocus=Window{' + state.window + ' u0 ' + state.name + '/.Main}\nmFocusedApp=ActivityRecord{a u0 ' + state.name + '/.Main t1}')
    }

    if (args[3] === 'pm') { return result('package:' + file + '=' + state.name + ' versionCode:' + state.version + ' installer=' + state.installer) }

    if (args[3] === 'sha256sum') { return result(state.digest + '  ' + file) }

    if (args[3] === 'content' && args[4] === 'query') {
      return result('Row: 0 lesson=v1.' + state.account + '.' + state.phase + '.q2.' +
        (state.phase === 'armed' ? 'none.none.' : 'item2.title2.') + state.nonce)
    }

    if (args[3] === 'content' && args[4] === 'call') {
      state.calls++
      expect(state.stage).toBe('pending')
      expect(args.at(-1)).toBe(nonce + '.title')
      state.phase = 'receipt'

      if (state.loss) { throw new Error('private diagnostic') }

      return result('received')
    }

    throw new Error('Unexpected command')
  })

  const dispatch = vi.fn<NonNullable<UsbCaller['dispatch']>>(async ({ body, profile, path }, connection) => {
    expect(connection).toBe('local')
    expect(profile).toBe('shop')
    expect(path).toContain('business_id=' + scope.business + '&topic_id=' + scope.topic)

    if (body?.action === 'begin') { state.stage = 'pending'; state.revision++ }

    if (body?.action === 'finish') { state.stage = 'verified'; state.revision++ }

    if (body?.action === 'bind') { state.stage = 'linked'; state.revision++; state.app = body.app as PhoneApp }

    return { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64),
      blocked: state.takeover && body?.action === 'status' && state.stage === 'pending', app: state.stage === 'none' ? undefined : state.app,
      login: 'alpha', stage: state.stage, revision: state.revision, mode: 'title' }
  })

  const confirmLesson = vi.fn<NonNullable<UsbCaller['confirmLesson']>>(async () => true)
  const caller = { dispatch, confirmLesson, current: () => !state.stopped, id: 1, confirm: async () => true }
  const base = { profile: 'shop', connectionId: 'local' as const }

  async function connect() {
    const manager = createUsbSession(usbAdb(run), Date.now, androidBindings(() => filename))
    const list = await manager.invoke(caller, { ...base, action: 'list' })

    if (list.kind !== 'devices') { throw new Error('no devices') }
    const ticket = list.devices[0].ticket
    const opened = await manager.invoke(caller, { ...base, ticket, action: 'open' })

    if (opened.kind !== 'connected') { throw new Error('not connected') }
    const phone: UsbPhone = opened.phone

    return async (operation: PhoneLesson['operation'] | 'recoveries') => {
      if (operation === 'recoveries') {
        return manager.invoke(caller, usbRequest({ ...base, action: operation, ticket, scope, sites: [site] })!)
      }

      const request = usbRequest({ ...base, action: 'lesson', ticket: phone.ticket, scope,
        lesson: { operation, site, revision: state.revision } })

      return manager.invoke(caller, request!)
    }
  }

  return { registry, state, nonce, run, connect, dispatch, confirmLesson }
}

it('matches existing site aliases after reconnect without reading app data or returning tokens', async () => {
  const { run, connect, dispatch, confirmLesson } = fixture()
  await (await connect())('status')
  const alias = dispatch.mock.calls[0][0].body?.device
  expect(alias).toMatch(/^[a-f0-9]{64}$/)
  dispatch.mockClear()
  const row = { site, kind: 'trial', login: 'alpha', card: 'q2' }
  dispatch.mockResolvedValueOnce({ pending: [{ ...row, device: alias, permit: 'private', nonce: 'secret' }] })
  const invoke = await connect()
  expect(await invoke('recoveries')).toEqual({ kind: 'recoveries', pending: [row] })
  expect(dispatch.mock.calls[0][0].body).toEqual({
    action: 'recoveries', devices: { [site]: alias }, account: scope.account, epoch: scope.epoch
  })
  expect(run.mock.calls.every(([args]) => !args.includes('content'))).toBe(true)
  expect(confirmLesson).not.toHaveBeenCalled()
  dispatch.mockResolvedValueOnce({ pending: [{ ...row, site: 'manual-' + 'a'.repeat(32) }] })
  expect(await invoke('recoveries')).toMatchObject({ kind: 'error' })
})

it('rejects device identifiers and unbounded recovery requests from the renderer', () => {
  const input = { profile: 'shop', connectionId: 'local', ticket: randomUUID(), action: 'recoveries', scope, sites: [site] }
  expect(usbRequest(input)).toEqual(input)

  for (const extra of [{ device: 'demo' }, { devices: {} }, { sites: [] }, { sites: ['https://example.org'] },
    { sites: [site, site] }, { sites: Array(4097).fill(site) }, { scope: { ...scope, epoch: 0 } }]) {
    expect(usbRequest({ ...input, ...extra })).toBeNull()
  }
})

it('permits no commands, samples, file paths, lesson identities or account observations from the renderer', () => {
  const lesson = { operation: 'begin', site, revision: 2 }
  const input = { profile: 'shop', connectionId: 'local', ticket: randomUUID(), action: 'lesson', scope, lesson }
  expect(usbRequest(input)).toEqual(input)

  for (const extra of [{ sample: {} }, { apk: '/tmp' }, { revision: -1 }, { account: 'alpha' }, { operation: 'send' },
    { operation: 'boardGuard' }, { operation: 'boardPhone', permit: 'x' }, { site: 'other' }]) {
    expect(usbRequest({ ...input, lesson: { ...lesson, ...extra } })).toBeNull()
  }
})

it.each(['owner', 'other', 'unconfirmed', 'refused'])('checks %s before retiring an unissued claim, with no phone content call', async mode => {
  const { state, connect, dispatch, run, confirmLesson } = fixture()
  state.version = '2'

  const current = { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64), blocked: false,
    app: { ...app, version: '2' }, login: 'alpha', stage: 'verified', revision: 2, mode: 'title' }

  const board = { state: 'pending', card: 'q2', surface: 'phone', owner: mode !== 'other', can_cancel: mode !== 'unconfirmed' }
  dispatch.mockResolvedValueOnce({ ...current, board }).mockResolvedValueOnce({
    ...current, revision: 3, board: { state: 'ready', card: 'q2' }
  })

  if (mode === 'refused') { confirmLesson.mockResolvedValue(false) }
  const reply = await (await connect())('boardCancel')
  expect(run.mock.calls.some(([args]) => args[3] === 'content')).toBe(false)
  expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(mode === 'owner' ? ['status', 'boardCancel'] : ['status'])

  if (mode === 'owner') {
    expect(reply).toMatchObject({ kind: 'lesson', state: { revision: 3, board: { state: 'ready' } } })
    expect(confirmLesson).toHaveBeenCalledOnce()
    expect(dispatch.mock.calls[1][0].body).not.toHaveProperty('sample')
  } else if (mode === 'refused') {
    expect(reply).toMatchObject({ kind: 'lesson', state: { board } })
  } else { expect(confirmLesson).not.toHaveBeenCalled() }
})

it.each(['already', 'concurrent', 'lost', 'web'])('reads the same card on %s without another device call or disconnect', async mode => {
  const { state, connect, dispatch, confirmLesson } = fixture()
  state.version = '2'
  state.stage = 'verified'
  state.phase = 'ready'

  const initial = { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64), blocked: false,
    app: { ...app, version: '2' }, login: 'alpha', stage: 'verified', revision: 2, mode: 'title' }

  const board = { state: mode === 'web' ? 'saved' : 'pending', card: 'q2', owner: mode === 'lost',
    surface: mode === 'web' ? 'web' : 'phone' }

  let claimed = mode === 'already'
  dispatch.mockImplementation(async ({ body }) => {
    if (body?.action === 'status') {
      return { ...initial, board: claimed ? board : { state: 'ready', card: 'q2' } }
    }

    claimed = true
    throw new Error('response unavailable')
  })
  const invoke = await connect()
  const operation = mode === 'web' ? 'boardWeb' : 'boardPhone'
  expect(await invoke(operation)).toMatchObject({ kind: 'lesson', state: { board } })
  expect(await invoke(operation)).toMatchObject({ kind: 'lesson', state: { board } })
  expect(confirmLesson).toHaveBeenCalledTimes(mode === 'already' ? 0 : 1)
  expect(dispatch.mock.calls.filter(([req]) => req.body?.action !== 'status')).toHaveLength(mode === 'already' ? 0 : 1)
  expect(state.calls).toBe(0)
})

it('shows an already reconciled phone receipt without touching the phone again', async () => {
  const { state, connect, dispatch, confirmLesson } = fixture()

  const latest = { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64), blocked: false,
    app: { ...app, version: '2' }, login: 'alpha', stage: 'verified', revision: 2, mode: 'title',
    board: { state: 'saved', card: 'q2', owner: true, surface: 'phone' } }

  dispatch.mockResolvedValue(latest)
  const invoke = await connect()
  expect(await invoke('boardReceipt')).toMatchObject({ kind: 'lesson', state: { board: latest.board } })
  expect(confirmLesson).not.toHaveBeenCalled()
  expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(['status'])
  expect(state.calls).toBe(0)
})

it.each(['login', 'origin', 'revision', 'card', 'app', 'blocked', 'ready'])('refuses a mismatched %s after an interrupted claim', async change => {
  const { state, connect, dispatch } = fixture()
  state.version = '2'
  state.phase = 'ready'

  const initial = { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64), blocked: false,
    app: { ...app, version: '2' }, login: 'alpha', stage: 'verified', revision: 2, mode: 'title' }

  const board = { state: 'saved', card: 'q2', owner: false, surface: 'phone' }

  const changes = { login: { login: 'beta' }, origin: { origin: 'https://other.example' }, revision: { revision: 4 },
    app: { app }, card: { board: { ...board, card: 'q1' } }, blocked: { blocked: true }, ready: { board: { state: 'ready', card: 'q2' } } }

  dispatch.mockResolvedValueOnce({ ...initial, board: { state: 'ready', card: 'q2' } })
    .mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ ...initial, board, ...changes[change as keyof typeof changes] })
  const invoke = await connect()
  expect((await invoke('boardPhone')).kind).toBe('error')
  expect(state.calls).toBe(0)
})

it.each(['mismatch', 'expired', 'cancel', 'takeover'])('keeps the board closed on %s before a device write', async fault => {
  const { state, connect, confirmLesson, dispatch } = fixture()
  state.version = '2'
  state.stage = 'verified'
  state.phase = 'ready'
  const claim = 'c'.repeat(32)

  const initial = { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64), blocked: false,
    app: { ...app, version: '2' }, login: 'alpha', stage: 'verified', revision: 2, mode: 'title' }

  if (fault === 'cancel') { confirmLesson.mockResolvedValue(false) }
  dispatch.mockImplementation(async ({ body }) => {
    if (body?.action === 'status') { return { ...initial, board: { state: 'ready', card: 'q2' } } }
    const board = { state: 'pending', surface: 'phone', owner: true, card: 'q2' }

    if (body?.action === 'boardPhone') { return { ...initial, board, claim } }
    expect(body?.action).toBe('boardGuard')

    if (fault === 'takeover') { throw new Error('suspended') }

    return { ...initial, board, permit: { operation: 'lesson_card', id: 'a'.repeat(32),
      attempt_id: fault === 'mismatch' ? 'b'.repeat(32) : claim, expires: Date.now() / 1000 + (fault === 'expired' ? -1 : 5) } }
  })
  const invoke = await connect()
  const result = await invoke('boardPhone')
  expect(result).toMatchObject({ kind: 'lesson', state: { board: { state: fault === 'cancel' ? 'ready' : 'pending' } } })
  expect(dispatch).toHaveBeenCalledTimes(fault === 'cancel' ? 1 : 3)
  expect(JSON.stringify(result)).not.toContain(claim)
  expect(state.calls).toBe(0)
})

it.each(['selection', 'owner', 'takeover', 'window', 'package', 'sample', 'login', 'expired', 'after-read', 'after-check'])(
  'never dispatches a card when %s changes during the permit round trip', async change => {
    const { state, connect, dispatch } = fixture()
    Object.assign(state, { version: '2', stage: 'verified', phase: 'ready' })

    const initial = { origin: 'https://coast.example.org', permission: 'none', review: 'e'.repeat(64), blocked: false,
      app: { ...app, version: '2' }, login: 'alpha', stage: 'verified', revision: 2, mode: 'title' }

    const board = { state: 'pending', surface: 'phone', owner: true, card: 'q2' }
    const claim = 'c'.repeat(32)
    const permit = { operation: 'lesson_card', id: 'a'.repeat(32), attempt_id: claim, expires: Date.now() / 1000 + 6 }
    const now = vi.spyOn(Date, 'now')
    let issued = false
    let checks = 0

    dispatch.mockImplementation(async ({ body }) => {
      if (body?.action === 'boardPhone') { return { ...initial, claim, board } }

      if (body?.action === 'boardGuard') {
        issued = true

        if (change === 'window') { state.window = 'de' }

        if (change === 'package') { state.digest = 'b'.repeat(64) }

        if (change === 'sample') { state.nonce = randomUUID() }

        if (change === 'login') { state.account = 'beta' }

        return { ...initial, board, permit }
      }

      if (!issued) { return { ...initial, board: { state: 'ready', card: 'q2' } } }

      checks++

      if (checks === 2 && change === 'after-check') { state.window = 'ed' }

      if (change === 'expired') { now.mockReturnValue(permit.expires * 1000) }

      const switched = change === 'selection' || (checks === 2 && change === 'after-read')

      return { ...initial, blocked: change === 'takeover', review: switched ? 'b'.repeat(64) : initial.review,
        board: { ...board, owner: change !== 'owner' } }
    })

    try {
      const result = await (await connect())('boardPhone')
      expect(issued).toBe(true)
      expect(state.calls).toBe(0)
      expect(result).toMatchObject({ kind: 'lesson', state: { board: { state: 'pending' } } })
      expect(dispatch.mock.calls.filter(([req]) => req.body?.action === 'boardGuard')).toHaveLength(1)
      expect(JSON.stringify(result)).not.toContain(permit.id)
    } finally { now.mockRestore() }
  })

it.each(['sample', 'account', 'window', 'package', 'mode', 'login', 'after-read'])(
  'stops a trial when %s changes during the last status request', async change => {
    const { state, connect, dispatch } = fixture()

    const candidate = { origin: 'https://coast.example.org', permission: 'none', blocked: false, app,
      mode: 'title', login: 'alpha', stage: 'candidate', revision: 2, review: 'a'.repeat(64) }

    const pending = { ...candidate, stage: 'pending', revision: 3 }
    dispatch.mockResolvedValueOnce(candidate).mockResolvedValueOnce(pending).mockImplementationOnce(async () => {
      if (change === 'sample') { state.nonce = randomUUID() }

      if (change === 'account') { state.account = 'beta' }

      if (change === 'window') { state.window = 'fd' }

      if (change === 'package') { state.digest = 'b'.repeat(64) }

      return { ...pending, mode: change === 'mode' ? 'summary' : 'title', login: change === 'login' ? 'beta' : 'alpha' }
    }).mockResolvedValue({ ...pending, review: change === 'after-read' ? 'c'.repeat(64) : pending.review })
    const result = await (await connect())('begin')
    expect(state.calls).toBe(0)
    expect(result).toMatchObject({ kind: 'lesson', state: { stage: 'pending' } })
  })

it.each(['cancel', 'digest', 'package', 'version', 'installer', 'account', 'window', 'focus'])('fences a trial after %s', async change => {
  const { state, connect, confirmLesson, run } = fixture()
  confirmLesson.mockImplementationOnce(async () => {
    if (change === 'digest') {state.digest = 'e'.repeat(64)}

    if (change === 'package') {state.name = 'org.other'}

    if (change === 'version') {state.version = '2'}

    if (change === 'installer') {state.installer = 'org.other'}

    if (change === 'account') {state.account = 'beta'}

    if (change === 'window') {state.window = 'd1'}

    if (change === 'focus') {state.stopped = true}

    return change !== 'cancel'
  })
  const invoke = await connect()
  expect((await invoke('begin')).kind).toBe(change === 'cancel' ? 'lesson' : 'error')
  expect(confirmLesson).toHaveBeenCalledOnce()
  expect(state.calls).toBe(0)

  if (change !== 'account') { expect(run.mock.calls.some(([args]) => args[3] === 'content')).toBe(false) }
})

it('never invokes a provider for an ordinary foreground package', async () => {
  const { state, connect, run } = fixture()
  Object.assign(state, { name: 'org.other', stage: 'none', revision: 0 })
  const invoke = await connect()
  expect(await invoke('bind')).toMatchObject({ kind: 'lesson', state: { stage: 'linked', packageName: 'org.other' } })
  expect(await invoke('recheck')).toMatchObject({ kind: 'lesson', message: expect.stringContaining('未核验手机登录账号') })
  state.digest = 'e'.repeat(64)
  expect((await invoke('recheck')).kind).toBe('error')
  expect(run.mock.calls.some(([args]) => args[3] === 'content')).toBe(false)
})

it('keeps a trial pending if topic selection changed after reserving it', async () => {
  const { state, connect, dispatch } = fixture()

  const initial = { origin: 'https://coast.example.org', permission: 'none', blocked: false, app,
    mode: 'title', login: 'alpha', stage: 'candidate', revision: 2, review: 'a'.repeat(64) }

  const pending = { ...initial, stage: 'pending', revision: 3 }
  dispatch.mockResolvedValueOnce(initial).mockResolvedValueOnce(pending)
    .mockResolvedValueOnce({ ...pending, review: 'b'.repeat(64) })
  const result = await (await connect())('begin')
  expect(state.calls).toBe(0)
  expect(result).toMatchObject({ kind: 'lesson', state: { stage: 'pending' } })
  expect(dispatch.mock.calls[1][0].body?.review).toBe(initial.review)
  expect(JSON.stringify(result)).not.toContain(initial.review)
})

it('stops before a trial if the account changes hands after the reservation', async () => {
  const { state, connect } = fixture()
  state.takeover = true
  const invoke = await connect()
  expect(await invoke('begin')).toMatchObject({ kind: 'lesson', state: { stage: 'pending' } })
  expect(state.calls).toBe(0)
})

it('recovers from a lost receipt across sessions by reading only, never exporting the attempt or digest', async () => {
  const { state, connect, nonce, confirmLesson } = fixture()
  state.loss = true
  const pending = await (await connect())('begin')
  expect(pending).toMatchObject({ kind: 'lesson', state: { stage: 'pending' } })
  expect(JSON.stringify(pending)).not.toContain(nonce)
  expect(JSON.stringify(pending)).not.toContain(state.digest)
  expect((await (await connect())('begin')).kind).toBe('error')
  expect(await (await connect())('finish')).toMatchObject({ kind: 'lesson', state: { stage: 'verified' } })
  expect(confirmLesson.mock.calls.every(([info]) => info.pin)).toBe(true)
  expect(state.calls).toBe(1)
})

it('uses separate device aliases for each profile and platform, invalidated on forget', () => {
  const { registry } = fixture()
  const first = registry.deviceAlias('shop', 'demo', site)
  expect(registry.deviceAlias('shop', 'demo', site + 'b')).not.toBe(first)
  expect(registry.deviceAlias('other', 'demo', site)).not.toBe(first)
  const binding = registry.bind('shop', 'demo', 'adb-demo-aabb', registry.revision())
  registry.remove('shop', binding)
  expect(registry.deviceAlias('shop', 'demo', site)).not.toBe(first)
})
