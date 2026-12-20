/** Only for the disposable, version-checked inbox emulator. */
import assert from 'node:assert/strict'
import { emulator } from './emulator.mjs'

export async function comparePhone({ sdk, apk, home, send, action, command }) {
  const active = 'org.operations.inbox'
  const { session, usbRequest, sha, adb, controls, tap, serial } = await emulator(sdk, apk, active, home)
  const scope = { business: command.scope.business_id, topic: command.scope.topic_id,
    account: command.payload.account_slot, epoch: command.payload.run_epoch }
  const path = '/workspaces/phone-metrics'
  const caller = {
    id: 17, current: () => true, confirm: async () => true,
    confirmMetrics: async review => review.digest === sha && (!review.saving || review.saving.principal === 'fixture'),
    dispatch: async (request, connection) => {
      assert.equal(connection, 'local')
      assert.equal(request.path, '/api/plugins/operations' + path + '?' +
        new URLSearchParams({ business_id: scope.business, topic_id: scope.topic }))
      assert.ok(!JSON.stringify(request).includes(serial))
      assert.doesNotMatch(JSON.stringify(request), /https:|SECRET|xsec_token/)
      const [code, result] = await send({ path, body: request.body })
      assert.equal(code, 200, JSON.stringify(result))
      return result
    }
  }
  const invoke = async (action, fields = {}) => {
    const input = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(input)
    return session.invoke(caller, input)
  }
  const provider = async key => adb('exec-out', 'content', 'query', '--user', '0', '--uri',
    'content://org.operations.inbox.reference/' + key)
  const share = async (note, text) => {
    const url = 'https://www.xiaohongshu.com/explore/' + note + '?xsec_token=SECRET'
    await adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.ShareActivity', '-a',
      'android.intent.action.SEND', '-t', 'text/plain', '--es', 'android.intent.extra.TEXT', "'" + url + '\n' + text + "'")
    const screen = await controls()
    assert.doesNotMatch(screen, /SECRET|xsec_token/)
    assert.match(await provider('metrics'), /reference=closed$/)
    return screen
  }
  await adb('shell', 'wm', 'density', '160')
  try {
    const note = command.payload.note_id
    const button = '允许电脑核对作品计数'
    for (const text of ['点赞 1.2万', '点赞 1 点赞 2', '评论 4 私密正文', '收藏 -2', '评论 3\n采样时间 2099-01-01T00:00:00Z']) {
      assert.ok(!(await share(note, text)).includes(button), 'Unexpected measurement from ' + text)
    }
    assert.ok((await share(note, '点赞 0 收藏 1,234 评论 31\n采样时间 2026-12-19T09:00:00+08:00')).includes(button))
    await tap(button)
    assert.match(await provider('current'), /reference=closed$/)
    assert.match(await provider('article'), /reference=closed$/)
    const ticket = (await invoke('list')).devices[0].ticket
    await invoke('open', { ticket })
    const read = () => invoke('metrics', { ticket, scope })
    for (let n = 0; n < 2; n++) {
      const reply = await read()
      assert.equal(reply.kind, 'reference', JSON.stringify(reply))
      assert.match(reply.message, /已保存/)
    }
    const { web_metrics } = await send({ detail: true })
    assert.deepEqual(web_metrics.samples[0].counts, { likes: 0, comments: 27 })
    assert.equal(web_metrics.phone_shares.length, 1)
    const [sample] = web_metrics.phone_shares
    assert.equal(sample.source, 'share')
    assert.deepEqual(sample.counts, { likes: 0, saves: 1234, comments: 31 })
    assert.equal(Date.parse(sample.observed_at), Date.parse('2026-12-19T01:00:00Z'))
    assert.equal((await send({ path: '/actions/' + action + '/withdraw-sample', body: { id: sample.id } }))[0], 200)
    assert.match((await read()).message, /撤回/)
    assert.deepEqual((await send({ detail: true })).web_metrics.phone_shares, [])
    await adb('shell', 'input', 'keyevent', 'HOME')
    assert.match(await provider('metrics'), /reference=closed$/)
    await invoke('close', { ticket })
    console.log('Android share: 27 web vs 31 shared comments, one event, withdrawal held, background closed')
  } finally {
    await adb('shell', 'wm', 'density', 'reset')
  }
}
