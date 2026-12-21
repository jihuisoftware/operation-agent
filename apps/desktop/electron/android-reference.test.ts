import { createHash, randomUUID } from 'node:crypto'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { androidBindings } from './android-bindings'
import { type Run, usbAdb } from './android-usb-adb'
import { createUsbSession, type UsbCaller, usbRequest } from './android-usb-session'

const scope = { business: 'a'.repeat(32), topic: 'b'.repeat(32), account: 'c'.repeat(32), epoch: 5 }
const base = { profile: 'work', connectionId: 'local' as const }
const reviewKey = 'b'.repeat(64)
const dirs: string[] = []
const site = 'manual-' + 'd'.repeat(32)
const origin = 'https://books.example'
const hash = (value: string) => createHash('sha256').update(value).digest('hex')

afterEach(() => {
  for (const dir of dirs.splice(0)) { rmSync(dir, { recursive: true, force: true }) }
})

function editedResponse(action: string) {
  if (action === 'reply_review') {return {check:hash('review'),phone:1,sequence:6}}

  if (action === 'receive') {throw new Error('lost acknowledgement')}

  return {state:'accepted',phone:1,sequence:6}
}

async function fixture(article = false) {
  const dir = mkdtempSync(path.join(tmpdir(), 'phone-reference-'))
  dirs.push(dir)

  const state = {
    app: 'org.operations.inbox', digest: 'a'.repeat(64), serial: 'physicalDevice', window: 'bc', login: 'owner',
    event: randomUUID() as string, comment: 'original', active: true, queries: 0, edited: '',
    preview: 'ready', writes: 0, lostDraft: false, match: true,
    mark: '2.shorten', lostFeedback: false, trial: false, reply: false, receipts: false, recorded: false,
    counters: '0.x.14', shared: Date.now(),
    route: 'post', expectedRoute: 'post', articleProtocol: 'a1',
    version: article ? '2' : '1', address: hash(origin + '/post/demo')
  }

  const file = '/data/app/~~abc==/org.operations.inbox-xyz==/base.apk'
  const buffers: Buffer[] = []
  const slot = () => state.reply ? 'reply' : state.trial ? 'trial' : 'draft'

  const run: Run = async (args, _signal, _maxBytes, secret) => {
    const cmd = args.join(' ')

    if (cmd === 'devices -l') { return Buffer.from('physicalDevice device usb:1 transport_id:9') }

    if (cmd === '-t 9 exec-out getprop ro.serialno') { return Buffer.from(state.serial) }

    if (cmd === '-t 9 exec-out getprop ro.build.version.sdk') { return Buffer.from('30') }

    if (cmd === '-t 9 exec-out dumpsys power') { return Buffer.from('mWakefulness=Awake') }

    if (cmd === '-t 9 exec-out dumpsys window policy') { return Buffer.from('KeyguardServiceDelegate\n showing=false\n inputRestricted=false') }

    if (cmd === '-t 9 exec-out dumpsys window displays') {
      return Buffer.from('mCurrentFocus=Window{' + state.window + ' u0 ' + state.app + '/.Main}\nmFocusedApp=ActivityRecord{a u0 ' + state.app + '/.Main t1}')
    }

    if (cmd === '-t 9 exec-out content query --user 0 --uri content://org.operations.inbox.reference/draft-feedback') {
      const result = Buffer.from('Row: 0 reference=' + (state.mark ? ['mark1', state.event, state.preview, state.mark].join('.') : 'closed'))
      buffers.push(result)

      return result
    }

    if (cmd === '-t 9 exec-out content query --user 0 --uri content://org.operations.inbox.reference/draft') {
      const result = Buffer.from('Row: 0 reference=' + slot() + '1.' + state.event + '.' + state.preview)
      buffers.push(result)

      return result
    }

    if (cmd === '-t 9 shell -T content write --user 0 --uri content://org.operations.inbox.reference/' + slot() + '/' + state.event) {
      state.writes++
      const expected = '乔木\n周日见。\n\u{1f4da}'
      expect(secret?.toString()).toBe(hash(expected) + '\n' + expected)
      buffers.push(secret!)
      state.preview = state.match ? hash(expected) : '0'.repeat(64)

      if (state.lostDraft) {throw new Error('模拟传输响应中断')}

      return Buffer.alloc(0)
    }

    if (args[3] === 'pm') { return Buffer.from('package:' + file + '=' + state.app + ' versionCode:' + state.version + '  installer=null') }

    if (args[3] === 'sha256sum') { return Buffer.from(state.digest + '  ' + file) }

    if (cmd === '-t 9 exec-out content query --user 0 --uri content://org.operations.inbox.reference/metrics') {
      state.queries++
      const result = Buffer.from(`Row: 0 reference=m1.${state.event}.${'a'.repeat(24)}.${state.shared}.x.${state.counters}.${state.queries}`)
      buffers.push(result)

      return result
    }

    if (cmd === '-t 9 exec-out content query --user 0 --uri content://org.operations.inbox.reference/article') {
      state.queries++
      const result = Buffer.from(['Row: 0 reference=' + state.articleProtocol, state.event, hash(origin), state.route, state.address].join('.'))
      buffers.push(result)

      return result
    }

    if (cmd === '-t 9 exec-out content query --user 0 --uri content://org.operations.inbox.reference/current') {
      state.queries++
      const data = [state.edited ? 'v2' : 'v1',state.event,state.login,'post',state.comment]

      if (state.edited) {data.push(state.edited)}
      const result = Buffer.from('Row: 0 reference=' + data.join('.'))
      buffers.push(result)

      return result
    }

    throw new Error('not permitted')
  }

  const dispatch = vi.fn<NonNullable<UsbCaller['dispatch']>>(async request => {
    if (request.path.includes('/phone-draft?')) {
      if (request.body?.action === 'feedback' && state.lostFeedback) { throw new Error('模拟丢失') }

      if (request.body?.action.startsWith('feedback')) { return { state: 'saved' } }

      if (request.body?.action === 'trial_prepare') {
        return { review: reviewKey, title: '乔木', bytes: Buffer.byteLength('乔木\n周日见。\n📚'), topic: '主题', platform: 'book.example' }
      }

      if (request.body?.action === 'reply_probe') {
        return {state:state.recorded ? 'displayed' : 'pending',title:'乔木',topic:'主题'}
      }

      if (request.body?.action === 'reply_receipt') {
        state.recorded = true
        throw new Error('丢失显示登记响应')
      }

      return request.body?.action === 'prepare' || request.body?.action === 'reply_prepare'
        ? { review: reviewKey, title: '乔木', bytes: Buffer.byteLength('乔木\n周日见。\n📚'), topic: '主题', receipt:state.receipts }
        : { title: '乔木', body: '周日见。\n📚' }
    }

    if (request.path.includes('/phone-metrics?')) {
      return request.body?.action === 'prepare'
        ? { review: reviewKey, binding: 'f'.repeat(64), topic: '主题', principal: 'owner' }
        : { state: 'saved' }
    }

    if (article && request.body?.action === 'prepare') { return { review: reviewKey, binding: 'e'.repeat(64), origin, route: state.expectedRoute, topic: '读书' } }

    if (request.body?.action === 'prepare') { return { review: reviewKey, principal: 'owner', version: 3 } }

    if (request.body?.reply_digest) {return editedResponse(request.body.action)}

    return article && state.version === '4' ? { state: 'linked', phone: 2, sequence: 8 } : { state: 'linked' }
  })

  const confirmReference = vi.fn<NonNullable<UsbCaller['confirmReference']>>(async () => true)
  const manager = createUsbSession(usbAdb(run), Date.now, androidBindings(() => path.join(dir, 'phones.json')))
  const confirmArticle = vi.fn(async () => true)
  const confirmMetrics = vi.fn(async () => true)
  const confirmDraft = vi.fn<NonNullable<UsbCaller['confirmDraft']>>(async () => true)
  const confirmMark = vi.fn(async () => true)
  const caller = { id: 3, confirm: async () => true, current: () => state.active, dispatch, confirmReference, confirmArticle, confirmMetrics, confirmDraft, confirmMark }
  const list = await manager.invoke(caller, { ...base, action: 'list' })

  if (list.kind !== 'devices') { throw new Error('no device') }
  const ticket = list.devices[0].ticket
  await manager.invoke(caller, { ...base, action: 'open', ticket })
  const receive = () => manager.invoke(caller, { action: 'reference', ...base, ticket, scope })

  const share = () => manager.invoke(caller, { action: 'article', ...base, ticket, scope, site })

  const metrics = () => manager.invoke(caller, { action: 'metrics', ...base, ticket, scope })

  const draft = () => manager.invoke(caller, { action: 'draft', ...base, ticket, scope, draft: { id: 'one', revision: hash('one') } })

  const feedback = (owner = scope) => manager.invoke(caller, { action: 'draftFeedback', ...base, ticket, scope: owner })

  const trial = () => manager.invoke(caller, { action: 'draft', ...base, ticket, scope, draft: { id: 'one', revision: hash('one'), trial: true } })

  const reply = () => manager.invoke(caller, { action: 'draft', ...base, ticket, scope, draft: { id: hash('reply'), revision: hash('one'), reply: true } })

  const checkReply = () => manager.invoke(caller, { action: 'draft', ...base, ticket, scope, draft: { id: hash('reply'), revision: hash('one'), reply: true, receipt:true } })

  return { state, draft, trial, reply, checkReply, feedback, confirmMark, confirmDraft, receive, share, metrics, confirmMetrics, confirmArticle, confirmReference, buffers, dispatch }
}

it('recovers a lost acknowledgement without a second phone write or second receipt write', async () => {
  const { state, reply, dispatch } = await fixture()
  Object.assign(state, {version:'8',reply:true,receipts:true,lostDraft:true})
  expect((await reply()).kind).toBe('reference')
  expect(dispatch.mock.calls.map(([r]) => r.body?.action)).toEqual(['reply_prepare','reply_read','reply_receipt','reply_probe'])
  expect(dispatch.mock.calls[2][0].body).toMatchObject({digest:state.preview, event:state.event})
  expect(JSON.stringify(dispatch.mock.calls)).not.toContain('周日见')
  expect(state.writes).toBe(1)
})

it.each(['recover','cancel','replaced','empty'])('checks only the original displayed reply on %s', async kind => {
  const { state, checkReply, dispatch, confirmDraft } = await fixture()
  Object.assign(state, {version:'8',reply:true,preview:kind === 'empty' ? 'ready' : hash('shown')})
  confirmDraft.mockImplementationOnce(async () => {
    if (kind === 'replaced') {state.event = randomUUID()}

    return kind !== 'cancel'
  })
  const result = await checkReply()
  expect(state.writes).toBe(0)
  expect(state.recorded).toBe(kind === 'recover')
  expect(dispatch.mock.calls.every(([r]) => ['reply_probe','reply_receipt'].includes(r.body?.action))).toBe(true)

  if (kind === 'recover') {
    expect(confirmDraft.mock.calls[0][0]).toMatchObject({receipt:true})
    expect(result).toMatchObject({kind:'reference',message:expect.stringContaining('显示回执')})
  }
})

it('binds an approved reply to its reference phone and never retries a lost screen receipt', async () => {
  for (const action of ['trial', 'draft', 'reply'] as const) {
    const wrong = await fixture()
    Object.assign(wrong.state, {version:'8',reply:action !== 'reply'})
    expect((await wrong[action]()).kind).toBe('error')
    expect(wrong.dispatch).not.toHaveBeenCalled()
  }

  const { state, receive, reply, feedback, dispatch, confirmDraft } = await fixture()
  state.version = '8'
  expect((await receive()).kind).toBe('reference')
  const alias = dispatch.mock.calls.at(-1)![0].body?.device
  expect(typeof alias).toBe('string')
  dispatch.mockClear()
  state.reply = true
  confirmDraft.mockResolvedValueOnce(false)
  expect(await reply()).toMatchObject({kind:'reference',message:expect.stringContaining('取消')})
  expect(state.writes).toBe(0)
  state.lostDraft = true
  expect(await reply()).toMatchObject({kind:'reference',message:expect.stringContaining('回复')})
  expect(confirmDraft.mock.calls.at(-1)![0]).toMatchObject({reply:true})
  expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(['reply_prepare','reply_prepare','reply_read'])
  expect(dispatch.mock.calls.at(-1)![0].body?.device).toBe(alias)
  expect(JSON.stringify([dispatch.mock.calls, confirmDraft.mock.calls])).not.toContain('周日见')
  expect((await feedback()).kind).toBe('error')
  expect((await reply()).kind).toBe('error')
  expect(state.writes).toBe(1)
})

it('requires a separate trial ticket on version 7 and confirms the platform before releasing the text', async () => {
  for (const [version, slot] of [['6', true], ['7', false], ['7', true]] as const) {
    const wrong = await fixture()
    Object.assign(wrong.state, { version, trial: slot })
    const action = slot && version === '7' ? wrong.draft : wrong.trial
    expect((await action()).kind).toBe('error')
    expect(wrong.dispatch).not.toHaveBeenCalled()
  }

  const { state, trial, feedback, dispatch, confirmDraft } = await fixture()
  Object.assign(state, { version: '7', trial: true })
  state.lostDraft = true
  expect(await trial()).toMatchObject({ kind: 'reference', message: expect.stringContaining('试运营') })
  expect(confirmDraft.mock.calls[0][0]).toMatchObject({ platform: 'book.example' })
  expect(dispatch.mock.calls.map(([r]) => r.body?.action)).toEqual(['trial_prepare', 'trial_read'])
  expect(state.writes).toBe(1)
  expect((await feedback()).kind).toBe('error')
  expect((await trial()).kind).toBe('error')
  expect(state.writes).toBe(1)
})

it.each([false, true])('saves one mark for the displayed draft with separate consent, lost=%s', async lost => {
  const { state, draft, feedback, confirmMark, dispatch, buffers } = await fixture()
  Object.assign(state, { version: '6', lostFeedback: lost })
  expect(await draft()).toMatchObject({ kind: 'reference', feedback: 'ready' })
  expect(await feedback()).toMatchObject({ kind: 'reference', feedback: 'saved' })
  expect(confirmMark).toHaveBeenCalledOnce()
  expect(dispatch.mock.calls[2][0].body).toMatchObject({
    action: 'feedback', event: state.event, review: reviewKey, digest: state.preview, line: '2', reason: 'shorten'
  })
  expect(dispatch.mock.calls.map(([r]) => r.body?.action)).toEqual(
    ['prepare', 'read', 'feedback', ...(lost ? ['feedback_receipt'] : [])])
  expect(JSON.stringify([dispatch.mock.calls, confirmMark.mock.calls])).not.toContain('周日见')
  await feedback()
  expect(dispatch.mock.calls.filter(([r]) => r.body?.action === 'feedback')).toHaveLength(1)
  expect(buffers.every(buffer => buffer.every(byte => byte === 0))).toBe(true)
})

it.each(['event', 'digest', 'scope', 'cancel', 'reason', 'line', 'closed', 'window', 'swap'])('stops mismatched draft feedback %s', async change => {
  const { state, draft, feedback, confirmMark, dispatch } = await fixture()
  state.version = '6'
  expect(await draft()).toMatchObject({ feedback: 'ready' })

  if (change === 'event') {state.event = randomUUID()}

  if (change === 'digest') {state.preview = 'a'.repeat(64)}

  if (change === 'reason') {state.mark = '0.approve'}

  if (change === 'line') {state.mark = '3.verify'}

  if (change === 'closed') {state.mark = ''}
  confirmMark.mockImplementationOnce(async () => {
    if (change === 'window') {state.window = 'de'}

    if (change === 'swap') {state.mark = '1.verify'}

    return change !== 'cancel'
  })
  const result = await feedback(change === 'scope' ? { ...scope, topic: 'f'.repeat(32) } : scope)
  expect(result).not.toMatchObject({ feedback: 'saved' })
  expect(dispatch.mock.calls.map(([r]) => r.body?.action)).toEqual(['prepare', 'read'])
})

it.each([false, true])('streams one preview via stdin and verifies only the matching receipt, lost reply=%s', async lost => {
  const { state, draft, dispatch, confirmDraft, buffers } = await fixture()
  Object.assign(state, { version: '5', lostDraft: lost })
  const answer = await draft()
  expect(answer).toMatchObject({ kind: 'reference', message: expect.stringContaining('已在手机显示') })
  expect(JSON.stringify([answer, dispatch.mock.calls, confirmDraft.mock.calls])).not.toContain('周日见')
  expect(dispatch.mock.calls.map(([request]) => request.body?.action)).toEqual(['prepare', 'read'])
  expect(dispatch.mock.calls[1][0].body?.review).toBe(reviewKey)
  expect(confirmDraft).toHaveBeenCalledOnce()
  expect((await draft()).kind).toBe('error')
  expect(state.writes).toBe(1)
  expect(buffers.every(buffer => buffer.every(byte => byte === 0))).toBe(true)
})

it.each(['cancel', 'version', 'focus', 'ticket', 'account', 'receipt'])('fails closed on draft preview %s', async mode => {
  const { state, draft, confirmDraft, dispatch } = await fixture()
  state.version = mode === 'version' ? '4' : '5'
  state.match = mode !== 'receipt'
  confirmDraft.mockImplementation(async () => {
    if (mode === 'focus') {state.window = 'df'}

    if (mode === 'ticket') {state.event = randomUUID()}

    if (mode === 'account') {dispatch.mockRejectedValueOnce(new Error('状态变化'))}

    return mode !== 'cancel'
  })
  const answer = await draft()
  expect(answer.kind).toBe(mode === 'cancel' ? 'reference' : 'error')
  expect(state.writes).toBe(mode === 'receipt' ? 1 : 0)

  if (mode === 'receipt') {expect(JSON.stringify(answer)).toContain('核对')}
})

it('rechecks the pinned APK when a local read finishes after an app replacement', async () => {
  const { state, draft, dispatch, confirmDraft } = await fixture()
  state.version = '5'
  confirmDraft.mockImplementation(async () => {
    dispatch.mockImplementationOnce(async () => {
      state.digest = 'c'.repeat(64)

      return { title: '乔木', body: '周日见。\n📚' }
    })

    return true
  })
  expect((await draft()).kind).toBe('error')
  expect(state.writes).toBe(0)
})

it('accepts only a local existing draft and rejects renderer-supplied text', () => {
  const request = { ...base, action: 'draft', ticket: randomUUID(), scope, draft: { id: 'one', revision: hash('one') } }
  expect(usbRequest(request)).toEqual(request)
  expect(usbRequest({ ...request, draft: { ...request.draft, body: '任意正文' } })).toBeNull()
  expect(usbRequest({ ...request, connectionId: 'remote' })).toBeNull()
  const draft = {id:hash('message'), revision:hash('one'), reply:true}
  expect(usbRequest({...request,draft})).toEqual({...request,draft})
  expect(usbRequest({...request,draft:{...draft,trial:true}})).toBeNull()
  const receipt = {...request,draft:{...draft,receipt:true}}
  expect(usbRequest(receipt)).toEqual(receipt)
  expect(usbRequest({...request,draft:{...request.draft,receipt:true}})).toBeNull()
  expect(usbRequest({...request,draft:{...draft,receipt:true,digest:hash('shown')}})).toBeNull()
  expect(usbRequest({...request,draft:{...draft,body:'任意回复'}})).toBeNull()
})

it.each(['3', '4', '5', '6', '7','8'])('rechecks phone counters from version %s after native confirmation', async version => {
  const { state, metrics, confirmMetrics, dispatch, buffers } = await fixture()
  state.version = version
  expect((await metrics()).kind).toBe('reference')
  expect(confirmMetrics).toHaveBeenCalledTimes(2)
  expect(state.queries).toBe(2)
  expect(dispatch.mock.calls[0][0].body).not.toHaveProperty('counts')
  expect(dispatch.mock.calls[1][0].body).toMatchObject({ action: 'receive', counts: { likes: 0, comments: 14 },
    observed_ms: null, shared_ms: state.shared, age_ms: 2, note: 'a'.repeat(24) })
  expect(JSON.stringify(dispatch.mock.calls)).not.toContain(state.serial)
  expect(buffers.every(buffer => buffer.every(byte => !byte))).toBe(true)
})

it.each(['changed', 'cancelled', 'invalid', 'old', 'clock'])('discards %s phone counts', async mode => {
  const { state, metrics, confirmMetrics, dispatch } = await fixture()
  state.version = mode === 'old' ? '2' : '3'

  if (mode === 'invalid') { state.counters = '1.5万.x.14' }

  if (mode === 'clock') { state.shared -= 120000 }
  confirmMetrics.mockResolvedValueOnce(true).mockImplementationOnce(async () => {
    if (mode === 'changed') { state.counters = '0.x.99' }

    return mode !== 'cancelled'
  })
  expect((await metrics()).kind).toBe(mode === 'cancelled' ? 'reference' : 'error')
  expect(dispatch.mock.calls.every(([req]) => req.body?.action !== 'receive')).toBe(true)
})

it.each(['metrics', 'receive'] as const)('recovers %s only by querying the confirmed event once', async action => {
  const phone = await fixture()
  const { dispatch, state } = phone
  state.version = '4'
  const counts = action === 'metrics'
  const ready = counts ? { review: reviewKey, binding: 'f'.repeat(64), topic: '主题', principal: 'owner' } : { review: reviewKey, principal: 'owner', version: 3 }
  dispatch.mockResolvedValueOnce(ready).mockRejectedValueOnce(new Error('reply lost'))
    .mockResolvedValueOnce({ state: counts ? 'saved' : 'linked' })
  expect(await phone[action]()).toMatchObject({ kind: 'reference', message: expect.stringContaining(counts ? '已保存' : '已关联') })
  expect(state.queries).toBe(2)
  expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(['prepare', 'receive', 'receipt'])
  const [, [write], [lookup]] = dispatch.mock.calls
  expect(lookup).toEqual({ ...write, body: { ...write.body, action: 'receipt' } })
  expect(JSON.stringify(lookup)).not.toContain(state.serial)
})

it('does not fall back to legacy comment sharing on a malformed version response', async () => {
  const { dispatch, receive, state } = await fixture()
  dispatch.mockResolvedValueOnce({ review: reviewKey, principal: 'owner', version: 3, numbered: 'true' })
  expect((await receive()).kind).toBe('error')
  expect(dispatch).toHaveBeenCalledTimes(1)
  expect(state.queries).toBe(0)
})

it('recovers the original comment number after losing a write response', async () => {
  const { dispatch, receive, state } = await fixture()
  dispatch.mockResolvedValueOnce({ review: reviewKey, principal: 'owner', version: 3, numbered: true })
    .mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ state: 'waiting', phone: 2, sequence: 8 })
  expect(await receive()).toMatchObject({ kind: 'reference', message: expect.stringContaining('手机 2 · 线索 8') })
  expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(['prepare', 'receive', 'receipt'])
  expect(state.queries).toBe(2)
})

it.each([{ state: 'linked' }, { state: 'manual', phone: 1, sequence: 0 }, { state: 'waiting', phone: '1', sequence: 2 }])(
  'does not confirm a malformed receipt from a numbered comment service %#', async reply => {
    const { dispatch, receive } = await fixture()
    dispatch.mockResolvedValueOnce({ review: reviewKey, principal: 'owner', version: 3, numbered: true })
      .mockResolvedValueOnce(null).mockResolvedValueOnce(reply)
    expect(await receive()).toMatchObject({ kind: 'error', message: expect.stringContaining('未确认') })
    expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(['prepare', 'receive', 'receipt'])
  })

it.each(['metrics', 'receive'] as const)('leaves %s pending when the old service rejects receipt lookup', async action => {
  const phone = await fixture()
  const { dispatch, state } = phone
  state.version = '4'

  const ready = action === 'metrics'
    ? { review: reviewKey, binding: 'f'.repeat(64), topic: '主题', principal: 'owner' } : { review: reviewKey, principal: 'owner', version: 3 }

  dispatch.mockResolvedValueOnce(ready).mockResolvedValueOnce(null).mockRejectedValueOnce(new Error('unsupported'))
  expect((await phone[action]()).kind).toBe('error')
  expect(state.queries).toBe(2)
  expect(dispatch.mock.calls.map(([req]) => req.body?.action)).toEqual(['prepare', 'receive', 'receipt'])
})

it('reports the phone counter limit only on a direct refusal', async () => {
  const { state, dispatch, metrics } = await fixture()
  state.version = '4'
  const ready = { review: reviewKey, binding: 'f'.repeat(64), topic: '主题', principal: 'owner' }
  dispatch.mockResolvedValueOnce(ready).mockResolvedValueOnce({ state: 'full' })
  expect(await metrics()).toMatchObject({ kind: 'reference', message: expect.stringContaining('20 条') })
  expect(dispatch).toHaveBeenCalledTimes(2)
  dispatch.mockResolvedValueOnce(ready).mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ state: 'full' })
  expect(await metrics()).toMatchObject({ kind: 'error', message: expect.stringContaining('未能确认') })
})

it('refuses counters and URLs supplied over the renderer bridge', () => {
  const request = { ...base, action: 'metrics', scope, ticket: randomUUID() }
  expect(usbRequest(request)).toEqual(request)
  expect(usbRequest({ ...request, counts: { likes: 6 } })).toBeNull()
  expect(usbRequest({ ...request, url: 'https://example.org' })).toBeNull()
})

it('takes the article digest only from a verified provider, never from renderer input', async () => {
  const request = { ...base, ticket: randomUUID(), action: 'article', scope, site }
  expect(usbRequest(request)).toEqual(request)

  for (const data of [{ address: 'c'.repeat(64) }, { event: randomUUID() }, { url: origin }, { site: 'unknown' }]) {
    expect(usbRequest({ ...request, ...data })).toBeNull()
  }

  const { state, share, dispatch, confirmArticle, buffers } = await fixture(true)
  const reply = await share()
  expect(reply).toMatchObject({ kind: 'reference', message: expect.stringContaining('同一网址') })
  expect(confirmArticle).toHaveBeenCalledTimes(2)
  expect(state.queries).toBe(2)
  expect(buffers.every(buf => buf.every(byte => !byte))).toBe(true)
  expect(dispatch.mock.calls[1][0].body).toMatchObject({ action: 'receive', address: state.address, origin: hash(origin), site })

  for (const secret of [state.address, state.serial, state.event, hash(origin)]) {
    expect(JSON.stringify(reply)).not.toContain(secret)
  }
})

it('checks a lost receipt once without another share or phone read', async () => {
  const { share, dispatch, state, confirmArticle } = await fixture(true)
  const ready = { review: reviewKey, binding: 'e'.repeat(64), origin, route: 'post', topic: '读书' }
  dispatch.mockResolvedValueOnce(ready).mockRejectedValueOnce(new Error('lost response'))
    .mockResolvedValueOnce({ state: 'linked', phone: 3, sequence: 100 })
  expect(await share()).toMatchObject({ kind: 'reference', message: expect.stringContaining('手机 3 · 线索 100') })
  expect(dispatch).toHaveBeenCalledTimes(3)
  const [, receive, check] = dispatch.mock.calls
  expect(receive[0].body?.action).toBe('receive')
  expect(check[0]).toEqual({ ...receive[0], body: { ...receive[0].body, action: 'receipt' } })
  expect(confirmArticle).toHaveBeenCalledTimes(2)
  expect(state.queries).toBe(2)
})

it.each([{ state: 'full' }, { state: 'linked' }, { state: 'waiting', phone: 1, sequence: 0 }])(
  'keeps a lost reply unresolved without a matching numbered receipt (%j)', async reply => {
    const { share, dispatch } = await fixture(true)
    dispatch.mockResolvedValueOnce({ review: reviewKey, binding: 'e'.repeat(64), origin, route: 'post', topic: '读书' })
      .mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(reply)
    expect(await share()).toMatchObject({ kind: 'error', message: expect.stringContaining('无法确认') })
    expect(dispatch.mock.calls.map(([request]) => request.body?.action)).toEqual(['prepare', 'receive', 'receipt'])
  }
)

it('does not send a receipt lookup after the window has lost ownership', async () => {
  const { share, dispatch, state } = await fixture(true)
  dispatch.mockResolvedValueOnce({ review: reviewKey, binding: 'e'.repeat(64), origin, route: 'post', topic: '读书' })
    .mockImplementationOnce(async () => {
      state.active = false
      throw new Error('window closed')
    })
  expect((await share()).kind).toBe('error')
  expect(dispatch.mock.calls.map(([request]) => request.body?.action)).toEqual(['prepare', 'receive'])
})

it('distinguishes a full article list from a lost receipt without resending', async () => {
  const { share, dispatch } = await fixture(true)
  const ready = { review: reviewKey, binding: 'e'.repeat(64), origin, route: 'post', topic: '读书' }
  dispatch.mockResolvedValueOnce(ready).mockResolvedValueOnce({ state: 'full' })
  expect(await share()).toMatchObject({ kind: 'reference', message: expect.stringContaining('未登记') })
  expect(dispatch).toHaveBeenCalledTimes(2)
  dispatch.mockResolvedValueOnce(ready).mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ state: 'unknown' })
  expect(await share()).toMatchObject({ kind: 'error', message: expect.stringContaining('无法确认') })
  expect(dispatch.mock.calls.at(-1)?.[0].body?.action).toBe('receipt')
  expect(dispatch.mock.calls.filter(([request]) => request.body?.action === 'receive')).toHaveLength(2)
})

it('rejects replacement of the phone article during desktop confirmation', async () => {
  const { share, state, confirmArticle, dispatch } = await fixture(true)
  confirmArticle.mockResolvedValueOnce(true).mockImplementationOnce(async () => {
    state.address = hash(origin + '/post/other')

    return true
  })
  expect((await share()).kind).toBe('error')
  expect(dispatch).toHaveBeenCalledOnce()
})

it('binds a localized article receipt to its exact language and retains version 4 comment support', async () => {
  const { state, share, dispatch } = await fixture(true)
  Object.assign(state, { version: '4', route: 'ja/post', expectedRoute: 'ja/post', articleProtocol: 'a2',
    address: hash(origin + '/ja/post/demo') })
  expect(await share()).toMatchObject({ kind: 'reference', message: expect.stringContaining('手机 2 · 线索 8') })
  expect(dispatch.mock.calls[1][0].body).toMatchObject({ route: 'ja/post', address: state.address })
  const old = await fixture()
  old.state.version = '4'
  expect((await old.receive()).kind).toBe('reference')
})

it.each([
  ['4', 'a2', 'ko/post'], ['4', 'a1', 'ja/post'], ['3', 'a2', 'ja/post'], ['4', 'a2', 'dm/post']
])('rejects incompatible localized article %s %s %s', async (version, articleProtocol, route) => {
  const { state, share, dispatch } = await fixture(true)
  Object.assign(state, { version, articleProtocol, route, expectedRoute: route === 'dm/post' ? route : 'ja/post' })
  expect((await share()).kind).toBe('error')
  expect(dispatch.mock.calls.some(([call]) => call.body?.action === 'receive')).toBe(false)
})

it.each(['ja/community/posts', 'library/guides', 'articles', 'zh-Hant/knowledge-base/discussions'])(
  'accepts an exact collection route %s only from the new article receipt', async route => {
    const { state, share, dispatch } = await fixture(true)
    Object.assign(state, { version: '10', route, expectedRoute: route, articleProtocol: 'a3',
      address: hash(origin + '/' + route + '/demo') })
    expect(await share()).toMatchObject({ kind: 'reference', message: expect.stringContaining('已在资料库关联') })
    expect(dispatch.mock.calls[1][0].body).toMatchObject({ route, address: state.address })
  })

it.each([
  ['9', 'a3', 'ja/community/posts'], ['10', 'a2', 'ja/community/posts'], ['10', 'a3', 'ja/post'],
  ['10', 'a3', 'forum/settings'], ['10', 'a3', 'private/posts'], ['11', 'a3', 'posts']
])('refuses an incompatible collection receipt %s %s %s', async (version, articleProtocol, route) => {
  const { state, share, dispatch } = await fixture(true)
  Object.assign(state, { version, articleProtocol, route, expectedRoute: route })
  expect((await share()).kind).toBe('error')
  expect(dispatch.mock.calls.some(([call]) => call.body?.action === 'receive')).toBe(false)
})

it('requires the second app version for articles and still accepts comment handoff from it', async () => {
  const old = await fixture()
  expect((await old.share()).kind).toBe('error')
  expect(old.state.queries).toBe(0)
  const compatible = await fixture()
  compatible.state.version = '2'
  expect((await compatible.receive()).kind).toBe('reference')
})

it('stops on an older comment service before opening a native confirmation or reading a share', async () => {
  const { receive, dispatch, state, confirmReference } = await fixture()
  dispatch.mockResolvedValueOnce({ principal: 'owner', version: 3 })
  expect((await receive()).kind).toBe('error')
  expect(state.queries).toBe(0)
  expect(confirmReference).not.toHaveBeenCalled()
  expect(dispatch).toHaveBeenCalledOnce()
})

it('does not accept identifiers, endpoints or reference text over the USB renderer bridge', () => {
  const request = { ...base, ticket: randomUUID(), action: 'reference', scope }
  expect(usbRequest(request)).toEqual(request)

  for (const extra of [{ post: 'p' }, { comment: 'c' }, { uri: 'custom' }, { data: 'payload' }, { scope: { ...scope, principal: 'x' } }]) {
    expect(usbRequest({ ...request, ...extra })).toBeNull()
  }
})

it.each(['accepted','cancel','change','old','old-backend'])('checks an actual phone reply only with explicit approval on %s', async kind => {
  const {state,dispatch,receive,confirmReference} = await fixture()
  Object.assign(state,{version:kind === 'old' ? '8' : '9',edited:hash('posted')})

  if (kind === 'old-backend') {
    dispatch.mockResolvedValueOnce({review:reviewKey,principal:'owner',version:3,numbered:true}).mockResolvedValueOnce(null)
  }

  confirmReference.mockImplementation(async review => {
    if (!review.post) {return true}
    expect(review.compare).toBe(true)

    if (kind === 'change') {state.edited = hash('changed')}

    return kind !== 'cancel'
  })
  const result = await receive()
  const actions = dispatch.mock.calls.map(([r]) => r.body.action)

  if (kind === 'accepted') {
    expect(result).toMatchObject({kind:'reference',message:expect.stringContaining('只读核对')})
    expect(actions).toEqual(['prepare','reply_review','receive','receipt'])
    expect(dispatch.mock.calls[2][0].body).toMatchObject({reply_digest:state.edited,check:hash('review')})
  } else {
    expect(actions).not.toContain('receive')
  }

  expect(JSON.stringify(confirmReference.mock.calls)).not.toContain(hash('posted'))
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
    account: scope.account, epoch: 5, version: 3, review: reviewKey, event: state.event, device: expect.stringMatching(/^[a-f0-9]{64}$/) })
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
