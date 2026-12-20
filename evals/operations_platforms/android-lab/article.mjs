/** Companion for ../article.mjs. Run only against the dedicated, verified AOSP emulator. */
import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { emulator } from './emulator.mjs'

export async function phoneArticle(sdk, apk, service, origin, beforeSave, prefix) {
  const temp = await mkdtemp(path.join(tmpdir(), 'ops-article-'))
  const app = 'org.operations.inbox'
  const { session, usbRequest, sha, adb, controls, tap, serial } = await emulator(sdk, apk, app, temp)
  const { site, scope } = await service.send({ handshake: true })
  const route = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const expectedRoute = prefix ? 'ja/post' : 'post'
  let received = 0
  const caller = {
    id: 41, current: () => true, confirm: async () => true,
    confirmArticle: async review => review.digest === sha && review.origin === origin && review.route === expectedRoute,
    dispatch: async (request, connection) => {
      assert.equal(connection, 'local')
      assert.equal(request.profile, 'lab')
      assert.equal(request.path, '/api/plugins/operations/workspaces/phone-articles?' + route)
      assert.ok(!JSON.stringify(request.body).includes(serial))
      assert.doesNotMatch(JSON.stringify(request.body), /https:|SECRET|\/post\/public/)
      if (request.body.action === 'receive') {
        assert.equal(request.body.route, expectedRoute)
        received++
      }
      return service.send({ phone: request.body })
    }
  }
  async function invoke(action, fields = {}) {
    const input = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(input)
    const result = await session.invoke(caller, input)
    assert.notEqual(result.kind, 'error', JSON.stringify(result))
    return result
  }
  async function share(url) {
    await adb('shell', 'am', 'start', '-W', '-S', '-n', app + '/.ShareActivity', '-a', 'android.intent.action.SEND',
      '-t', 'text/plain', '--es', 'android.intent.extra.TEXT', url)
    return controls()
  }
  const query = kind => adb('exec-out', 'content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/' + kind)
  try {
    await adb('shell', 'wm', 'density', '160')
    const url = origin + prefix + '/post/public'
    const invalid = await share(url + '?token=SECRET')
    assert.doesNotMatch(invalid, /SECRET|允许电脑核对公开文章/)
    assert.equal(await query('article'), 'Row: 0 reference=closed')
    if (prefix) {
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
    assert.match(output, prefix ? /^Row: 0 reference=a2\./ : /^Row: 0 reference=a1\./)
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
    await rm(temp, { recursive: true, force: true })
  }
}
