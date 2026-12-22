/** Companion for ../article.mjs. Run only against the dedicated, verified AOSP emulator. */
import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { dualSession, emulator } from './emulator.mjs'

export async function phoneArticle(sdk, apk, service, origin, beforeSave, expectedRoute, paired = false, lastSlot = false) {
  const temp = await mkdtemp(path.join(tmpdir(), 'ops-article-'))
  const app = 'org.operations.inbox'
  const first = await emulator(sdk, apk, app, temp)
  const { usbRequest, sha, adb, tap, serial } = first
  const peer = paired ? await emulator(sdk, apk, app, temp, false, true) : null
  const session = peer ? await dualSession(first, peer, temp) : first.session
  const { site, scope } = await service.send({ handshake: true })
  const route = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const collection = expectedRoute === 'ja/community/posts'
  let received = 0
  const race = lastSlot ? lastSlotRace(service) : null
  const caller = {
    id: 41, current: () => true, confirm: async () => true,
    confirmArticle: async review => review.digest === sha && review.origin === origin && review.route === expectedRoute,
    dispatch: async (request, connection) => {
      assert.equal(connection, 'local')
      assert.equal(request.profile, 'lab')
      assert.equal(request.path, '/api/plugins/operations/workspaces/phone-articles?' + route)
      assert.ok(!JSON.stringify(request.body).includes(serial))
      if (peer) assert.ok(!JSON.stringify(request.body).includes(peer.serial))
      assert.doesNotMatch(JSON.stringify(request.body), /https:|SECRET|\/post\/public/)
      assert.ok(!JSON.stringify(request.body).includes('/' + expectedRoute + '/public'))
      if (request.body.action === 'receive') {
        assert.equal(request.body.route, expectedRoute)
        received++
        if (race && received <= 2) return race.submit(request.body)
      }
      if (request.body.action === 'receipt') race.check(request.body)
      return service.send({ phone: request.body })
    }
  }
  async function invoke(action, fields = {}) {
    const input = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(input)
    let result = await session.invoke(caller, input)
    // Cross-collection rejection and last-slot cleanup can each add a read.
    // Only retry an explicit pre-admission rejection, never a missing receipt.
    if ((collection || race) && action === 'article' && result.kind === 'error' && result.retryAfterMs) {
      assert.match(result.message, /本次未执行/)
      await delay(result.retryAfterMs + 100)
      result = await session.invoke(caller, input)
    }
    assert.notEqual(result.kind, 'error', JSON.stringify(result))
    return result
  }
  async function share(url, phone = first) {
    await phone.adb('shell', 'am', 'start', '-W', '-S', '-n', app + '/.ShareActivity', '-a', 'android.intent.action.SEND',
      '-t', 'text/plain', '--es', 'android.intent.extra.TEXT', url)
    return phone.controls()
  }
  const query = kind => adb('exec-out', 'content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/' + kind)
  try {
    await adb('shell', 'wm', 'density', '160')
    const url = origin + '/' + expectedRoute + '/public'
    if (collection) {
      for (const path of ['/ja/community/posts/edit', '/docs/search', '/ja/private/posts/public', '/ja/community/posts/public?token=SECRET']) {
        assert.doesNotMatch(await share(origin + path), /SECRET|允许电脑核对公开文章/)
        assert.equal(await query('article'), 'Row: 0 reference=closed')
      }
      assert.ok((await share(origin + '/ja/forum/posts/public')).includes('/ja/forum/posts/public'))
      await tap('允许电脑核对公开文章')
      assert.match(await query('article'), /^Row: 0 reference=a3\./)
      const [device] = (await invoke('list')).devices
      await invoke('open', { ticket: device.ticket })
      const mismatch = await session.invoke(caller, usbRequest({ connectionId: 'local', profile: 'lab',
        action: 'article', ticket: device.ticket, site, scope }))
      assert.equal(mismatch.kind, 'error')
      assert.match(mismatch.message, /路径类型/)
      assert.equal(received, 0)
      await invoke('close', { ticket: device.ticket })
      await tap('停止并清空')
      console.log('a3 rejected navigation, private paths and same ID under another collection, zero receipts')
    }
    if (peer) {
      if (race) assert.equal(await service.send({ lastSlot: 'prepare' }), 'prepared')
      await peer.adb('shell', 'wm', 'density', '160')
      await Promise.all([first, peer].map(async phone => {
        assert.ok((await share(url, phone)).includes(url))
        await phone.tap('允许电脑核对公开文章')
      }))
      await checkPair(service, scope, site, invoke, expectedRoute, race)
      assert.equal(received, race ? 7 : 6)
      await Promise.all([first, peer].map(phone => phone.tap('停止并清空')))
      return
    }
    const invalid = await share(url + '?token=SECRET')
    assert.doesNotMatch(invalid, /SECRET|允许电脑核对公开文章/)
    assert.equal(await query('article'), 'Row: 0 reference=closed')
    if (expectedRoute === 'ja/post') {
      const unknown = await share(origin + '/dm/post/public')
      assert.doesNotMatch(unknown, /允许电脑核对公开文章/)
      assert.equal(await query('article'), 'Row: 0 reference=closed')
      const other = await share(origin + '/ko/post/public')
      assert.ok(other.includes('/ko/post/public'))
      await tap('允许电脑核对公开文章')
      const [device] = (await invoke('list')).devices
      await invoke('open', { ticket: device.ticket })
      const wrong = await session.invoke(caller, usbRequest({ connectionId: 'local', profile: 'lab',
        action: 'article', ticket: device.ticket, site, scope }))
      assert.equal(wrong.kind, 'error')
      assert.match(wrong.message, /路径类型/)
      assert.equal(received, 0)
      await invoke('close', { ticket: device.ticket })
      await tap('停止并清空')
    }
    const screen = await share(url)
    assert.ok(screen.includes(url))
    assert.equal(await query('article'), 'Row: 0 reference=closed')
    await tap('允许电脑核对公开文章')
    assert.equal(await query('current'), 'Row: 0 reference=closed')
    const output = await query('article')
    assert.doesNotMatch(output, /https:|public|SECRET/)
    assert.match(output, collection ? /^Row: 0 reference=a3\./ : expectedRoute === 'ja/post' ? /^Row: 0 reference=a2\./ : /^Row: 0 reference=a1\./)
    const [choice] = (await invoke('list')).devices
    await invoke('open', { ticket: choice.ticket })
    for (let repeat = 0; repeat < 2; repeat++) {
      const receipt = await invoke('article', { ticket: choice.ticket, site, scope })
      assert.match(receipt.message, beforeSave ? /已保留/ : /已在资料库关联/)
    }
    assert.equal(received, 2)
    await invoke('close', { ticket: choice.ticket })
    await tap('停止并清空')
    assert.equal(await query('article'), 'Row: 0 reference=closed')
    console.log('Android share', beforeSave ? 'before web' : 'after web', 'sensitive link refusal, foreground and replay checks passed')
  } finally {
    session.reset()
    await adb('shell', 'wm', 'density', 'reset')
    if (peer) await peer.adb('shell', 'wm', 'density', 'reset')
    await rm(temp, { recursive: true, force: true })
  }
}

function lastSlotRace(service) {
  const pair = []
  const results = Promise.withResolvers()
  let lost
  let checked = false
  return {
    async submit(body) {
      const index = pair.push(body) - 1
      const timer = setTimeout(() => results.reject(new Error('Missing second share')), 15000)
      try {
        if (pair.length === 2) results.resolve(service.send({ lastSlot: pair }))
        const replies = await results.promise
        assert.deepEqual(replies.map(row => row.state).sort(), ['full', 'linked'])
        if (replies[index].state === 'linked') {
          lost = body
          throw new Error('Injected loss of the accepted receipt')
        }
        return replies[index]
      } finally {
        clearTimeout(timer)
      }
    },
    check(body) {
      assert.equal(checked, false)
      assert.deepEqual(body, { ...lost, action: 'receipt' })
      checked = true
    },
    verified: () => checked
  }
}

async function reopenSlot(race, call, read, tickets, replies) {
  assert.ok(race.verified())
  const review = await call('list')
  assert.equal(review.items.length, 100)
  assert.equal(review.items.filter(item => item.state === 'expired').length, 1)
  assert.equal(review.items.filter(item => item.state === 'linked').length, 1)
  const loser = replies.findIndex(reply => reply.message.includes('未登记'))
  assert.ok(loser >= 0)
  assert.match(replies[1 - loser].message, /手机 2 · 线索 100。已在资料库关联/)
  const result = await call('withdraw_expired', { snapshot: review.expired_snapshot })
  assert.deepEqual(result, { withdrawn: 1 })
  replies[loser] = await read(tickets[loser])
  assert.match(replies[loser].message, /手机 3 · 线索 101。已在资料库关联/)
  console.log('99 synthetic shares, two Android requests for the last slot, one lost receipt reconciled, cleaned and admitted #101')
}

async function checkPair(service, scope, site, invoke, expectedRoute, race) {
  const first = (await invoke('list')).devices[0].ticket
  await invoke('open', { ticket: first })
  const devices = (await invoke('list')).devices
  assert.deepEqual(devices.map(device => device.state), ['occupied', 'device'])
  const second = devices[1].ticket
  await invoke('open', { ticket: second })
  const read = ticket => invoke('article', { ticket, site, scope })
  const call = (action, fields = {}) => service.send({ phone: { account: scope.account, epoch: scope.epoch, action, ...fields } })
  const tickets = [first, second]
  const replies = await Promise.all(tickets.map(read))
  if (race) await reopenSlot(race, call, read, tickets, replies)
  const linked = async () => {
    const { items } = await call('list')
    assert.equal(items.filter(row => row.state === 'waiting').length, race ? 98 : 0)
    return items.filter(row => row.state !== 'waiting')
  }
  const rows = await linked()
  assert.deepEqual(rows.map(row => row.phone), race ? [3, 2] : [2, 1])
  assert.equal(rows[0].source_id, rows[1].source_id)
  for (const row of rows) {
    assert.equal(row.route, expectedRoute)
    assert.equal(row.state, 'linked')
  }
  const matches = replies.map(reply => rows.find(row => reply.message.includes('手机 ' + row.phone + ' · 线索 ' + row.sequence)))
  assert.ok(matches[0] && matches[1] && matches[0].id !== matches[1].id)
  assert.deepEqual(await Promise.all([first, second].map(read)), replies)
  assert.deepEqual(await service.send({ linked: rows[0].source_id }).then(value => [value.shares, value.devices]), [2, 2])
  const edition = { id: matches[0].id, source: matches[0].source_id }
  const review = !race && expectedRoute === 'ja/community/posts' && await call('review_material', edition)
  if (review) {
    assert.equal(review.selected, false)
    await assert.rejects(call('pin_material', { ...edition, id: matches[1].id, review: review.review }), /重新核对/)
  }
  assert.equal((await call('withdraw', { id: matches[0].id })).state, 'withdrawn')
  if (review) {
    await assert.rejects(call('pin_material', { ...edition, review: review.review }), /线索/)
    console.log('same source on two Android devices, swapped and withdrawn confirmation rejected')
  }
  assert.match((await read(first)).message, /已撤回/)
  await invoke('close', { ticket: first })
  assert.deepEqual(await read(second), replies[1])
  assert.deepEqual(await linked(), [matches[1]])
  await invoke('close', { ticket: second })
  console.log('Two Android shares of one article: numbered receipts, selective withdrawal and survivor replay passed')
}
