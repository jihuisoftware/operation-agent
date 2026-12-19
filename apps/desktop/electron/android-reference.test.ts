import { randomUUID } from 'node:crypto'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { androidBindings } from './android-bindings'
import { type Run, usbAdb } from './android-usb-adb'
import { createUsbSession, type UsbCaller, usbRequest } from './android-usb-session'

const scope = { business: 'a'.repeat(32), topic: 'b'.repeat(32), account: 'c'.repeat(32), epoch: 5 }
const base = { profile: 'work', connectionId: 'local' as const }
const dirs: string[] = []

afterEach(() => {
  for (const dir of dirs.splice(0)) { rmSync(dir, { recursive: true, force: true }) }
})

async function fixture() {
  const dir = mkdtempSync(path.join(tmpdir(), 'phone-reference-'))
  dirs.push(dir)

  const state = {
    app: 'org.operations.inbox', digest: 'a'.repeat(64), serial: 'physicalDevice', window: 'bc', login: 'owner',
    event: randomUUID() as string, comment: 'original', active: true, queries: 0
  }

  const file = '/data/app/~~abc==/org.operations.inbox-xyz==/base.apk'
  const buffers: Buffer[] = []

  const run: Run = async args => {
    const cmd = args.join(' ')

    if (cmd === 'devices -l') { return Buffer.from('physicalDevice device usb:1 transport_id:9') }

    if (cmd === '-t 9 exec-out getprop ro.serialno') { return Buffer.from(state.serial) }

    if (cmd === '-t 9 exec-out getprop ro.build.version.sdk') { return Buffer.from('30') }

    if (cmd === '-t 9 exec-out dumpsys power') { return Buffer.from('mWakefulness=Awake') }

    if (cmd === '-t 9 exec-out dumpsys window policy') { return Buffer.from('KeyguardServiceDelegate\n showing=false\n inputRestricted=false') }

    if (cmd === '-t 9 exec-out dumpsys window displays') {
      return Buffer.from('mCurrentFocus=Window{' + state.window + ' u0 ' + state.app + '/.Main}\nmFocusedApp=ActivityRecord{a u0 ' + state.app + '/.Main t1}')
    }

    if (args[3] === 'pm') { return Buffer.from('package:' + file + '=' + state.app + ' versionCode:1  installer=null') }

    if (args[3] === 'sha256sum') { return Buffer.from(state.digest + '  ' + file) }

    if (cmd === '-t 9 exec-out content query --user 0 --uri content://org.operations.inbox.reference/current') {
      state.queries++
      const result = Buffer.from('Row: 0 reference=v1.' + state.event + '.' + state.login + '.post.' + state.comment)
      buffers.push(result)

      return result
    }

    throw new Error('not permitted')
  }

  const dispatch = vi.fn<NonNullable<UsbCaller['dispatch']>>(async request => {
    if (request.body?.action === 'prepare') { return { principal: 'owner', version: 3 } }

    return { state: 'linked' }
  })

  const confirmReference = vi.fn<NonNullable<UsbCaller['confirmReference']>>(async () => true)
  const manager = createUsbSession(usbAdb(run), Date.now, androidBindings(() => path.join(dir, 'phones.json')))
  const caller = { id: 3, confirm: async () => true, current: () => state.active, dispatch, confirmReference }
  const list = await manager.invoke(caller, { ...base, action: 'list' })

  if (list.kind !== 'devices') { throw new Error('no device') }
  const ticket = list.devices[0].ticket
  await manager.invoke(caller, { ...base, action: 'open', ticket })
  const receive = () => manager.invoke(caller, { action: 'reference', ...base, ticket, scope })

  return { state, receive, confirmReference, buffers, dispatch }
}

it('does not accept identifiers, endpoints or reference text over the USB renderer bridge', () => {
  const request = { ...base, ticket: randomUUID(), action: 'reference', scope }
  expect(usbRequest(request)).toEqual(request)

  for (const extra of [{ post: 'p' }, { comment: 'c' }, { uri: 'custom' }, { data: 'payload' }, { scope: { ...scope, principal: 'x' } }]) {
    expect(usbRequest({ ...request, ...extra })).toBeNull()
  }
})

it('verifies the app before reading, prompts before recording and sends only typed identifiers to the owning profile', async () => {
  const { receive, confirmReference, dispatch, state, buffers } = await fixture()
  const reply = await receive()
  expect(reply).toMatchObject({ kind: 'reference', message: expect.stringContaining('已关联') })
  expect(confirmReference.mock.calls[0][0]).toMatchObject({ principal: 'owner', pin: true })
  expect(confirmReference.mock.calls[1][0]).toMatchObject({ post: 'post', comment: 'original', pin: false })
  expect(state.queries).toBe(2)
  expect(buffers.every(buffer => buffer.every(byte => byte === 0))).toBe(true)
  const [request, connection] = dispatch.mock.calls[1]
  expect(connection).toBe('local')
  expect(request.profile).toBe('work')
  expect(request.path).toBe('/api/plugins/operations/messages/phone-observations?business_id=' + scope.business + '&topic_id=' + scope.topic)
  expect(request.body).toEqual({ action: 'receive', principal: 'owner', post: 'post', comment: 'original',
    account: scope.account, epoch: 5, version: 3, event: state.event, device: expect.stringMatching(/^[a-f0-9]{64}$/) })
  expect(JSON.stringify(dispatch.mock.calls)).not.toContain(state.serial)
  expect(JSON.stringify(reply)).not.toContain(state.event)
})

it.each(['cancel', 'wrongApp', 'digest', 'wrongAccount', 'changed', 'malformed', 'focus', 'stop'])('does not record after %s', async reason => {
  const { state, receive, confirmReference, dispatch } = await fixture()

  if (reason === 'wrongApp') { state.app = 'org.other' }

  if (reason === 'wrongAccount') { state.login = 'another' }

  if (reason === 'malformed') { state.comment = 'content?SECRET' }
  confirmReference.mockImplementation(async review => {
    if (reason === 'digest') { state.digest = 'b'.repeat(64) }

    if (review.post) {
      if (reason === 'changed') { state.event = randomUUID() }

      if (reason === 'focus') { state.active = false }

      return reason !== 'stop'
    }

    return reason !== 'cancel'
  })
  const reply = await receive()
  expect(reply.kind).toBe(['cancel', 'stop'].includes(reason) ? 'reference' : 'error')
  expect(JSON.stringify(reply)).not.toContain('SECRET')
  expect(dispatch.mock.calls.some(([request]) => request.body?.action === 'receive')).toBe(false)

  if (['cancel', 'wrongApp', 'digest'].includes(reason)) { expect(state.queries).toBe(0) }
})
