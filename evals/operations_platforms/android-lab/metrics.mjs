/** Only for the disposable, version-checked inbox emulator. */
import assert from 'node:assert/strict'
import { dualSession, emulator } from './emulator.mjs'
import { lostReceipts } from './lost-receipts.mjs'

export async function comparePhone({ sdk, apk, home, send, action, command }) {
  const active = 'org.operations.inbox'
  const first = await emulator(sdk, apk, active, home)
  const peer = process.argv.includes('--dual-phone') ? await emulator(sdk, apk, active, home, false, true) : null
  const session = peer ? await dualSession(first, peer, home) : first.session
  const { usbRequest, sha, adb, tap, serial } = first
  const scope = { business: command.scope.business_id, topic: command.scope.topic_id,
    account: command.payload.account_slot, epoch: command.payload.run_epoch }
  const path = '/workspaces/phone-metrics'
  const receipts = lostReceipts()
  const caller = {
    id: 17, current: () => true, confirm: async () => true,
    confirmMetrics: async review => review.digest === sha && (!review.saving || review.saving.principal === 'fixture'),
    dispatch: async (request, connection) => {
      assert.equal(connection, 'local')
      assert.equal(request.path, '/api/plugins/operations' + path + '?' +
        new URLSearchParams({ business_id: scope.business, topic_id: scope.topic }))
      assert.ok(!JSON.stringify(request).includes(serial))
      if (peer) assert.ok(!JSON.stringify(request).includes(peer.serial))
      assert.doesNotMatch(JSON.stringify(request), /https:|SECRET|xsec_token/)
      const [code, result] = await send({ path, body: request.body })
      assert.equal(code, 200, JSON.stringify(result))
      return receipts.deliver(request, result)
    }
  }
  const invoke = async (action, fields = {}) => {
    const input = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(input)
    return session.invoke(caller, input)
  }
  const provider = async (key, phone = first) => phone.adb('exec-out', 'content', 'query', '--user', '0', '--uri',
    'content://org.operations.inbox.reference/' + key)
  const share = async (note, text, phone = first) => {
    const url = 'https://www.xiaohongshu.com/explore/' + note + '?xsec_token=SECRET'
    await phone.adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.ShareActivity', '-a',
      'android.intent.action.SEND', '-t', 'text/plain', '--es', 'android.intent.extra.TEXT', "'" + url + '\n' + text + "'")
    const screen = await phone.controls()
    assert.doesNotMatch(screen, /SECRET|xsec_token/)
    assert.match(await provider('metrics', phone), /reference=closed$/)
    return screen
  }
  await adb('shell', 'wm', 'density', '160')
  try {
    const note = command.payload.note_id
    const button = '允许电脑核对作品计数'
    if (peer) await peer.adb('shell', 'wm', 'density', '160')
    for (const text of ['点赞 1.2万', '点赞 1 点赞 2', '评论 4 私密正文', '收藏 -2', '评论 3\n采样时间 2099-01-01T00:00:00Z']) {
      assert.ok(!(await share(note, text)).includes(button), 'Unexpected measurement from ' + text)
    }
    assert.ok((await share(note, '点赞 0 收藏 1,234 评论 31\n采样时间 2026-12-19T09:00:00+08:00')).includes(button))
    if (peer) {
      assert.ok((await share(note, '评论 19', peer)).includes(button))
      await peer.tap(button)
    }
    await tap(button)
    assert.match(await provider('current'), /reference=closed$/)
    assert.match(await provider('article'), /reference=closed$/)
    const ticket = (await invoke('list')).devices[0].ticket
    assert.equal((await invoke('open', { ticket })).kind, 'connected')
    const tickets = [ticket]
    if (peer) {
      const choices = (await invoke('list')).devices
      assert.deepEqual(choices.map(item => item.state), ['occupied', 'device'])
      tickets.push(choices[1].ticket)
      assert.equal((await invoke('open', { ticket: tickets[1] })).kind, 'connected')
    }
    const read = ticket => invoke('metrics', { ticket, scope })
    for (let n = 0; n < 2; n++) {
      const replies = await Promise.all(tickets.map(read))
      for (const reply of replies) {
        assert.equal(reply.kind, 'reference', JSON.stringify(reply))
        assert.match(reply.message, /已保存/)
      }
      if (n === 0) receipts.verify(tickets.length)
    }
    const { web_metrics } = await send({ detail: true })
    assert.deepEqual(web_metrics.samples[0].counts, { likes: 0, comments: 27 })
    assert.equal(web_metrics.phone_shares.length, tickets.length)
    const sample = web_metrics.phone_shares.find(row => row.counts.comments === 31)
    assert.ok(sample)
    const second = web_metrics.phone_shares.find(row => row.counts.comments === 19)
    if (peer) {
      assert.notEqual(second.phone, sample.phone)
      assert.equal(second.observed_at, null)
      assert.deepEqual(second.counts, { comments: 19 })
    }
    assert.equal(sample.source, 'share')
    assert.deepEqual(sample.counts, { likes: 0, saves: 1234, comments: 31 })
    assert.equal(Date.parse(sample.observed_at), Date.parse('2026-12-19T01:00:00Z'))
    assert.equal((await send({ path: '/actions/' + action + '/withdraw-sample', body: { id: sample.id } }))[0], 200)
    assert.match((await read(ticket)).message, /撤回/)
    assert.deepEqual((await send({ detail: true })).web_metrics.phone_shares, peer ? [second] : [])
    await adb('shell', 'input', 'keyevent', 'HOME')
    assert.match(await provider('metrics'), /reference=closed$/)
    await invoke('close', { ticket })
    if (peer) {
      assert.equal((await invoke('check', { ticket: tickets[1] })).kind, 'connected')
      assert.match((await read(tickets[1])).message, /已保存/)
      assert.deepEqual((await send({ detail: true })).web_metrics.phone_shares, [second])
      await peer.adb('shell', 'input', 'keyevent', 'HOME')
      await invoke('close', { ticket: tickets[1] })
      console.log('One window: 27 web vs 31 and 19 on two Android shares, concurrent replay isolated, second remained connected')
    } else {
      console.log('Android share: 27 web vs 31 shared comments, one event, withdrawal held, background closed')
    }
  } finally {
    await adb('shell', 'wm', 'density', 'reset')
    if (peer) await peer.adb('shell', 'wm', 'density', 'reset')
  }
}
