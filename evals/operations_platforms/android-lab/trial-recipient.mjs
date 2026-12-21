/** Only the inert test composer may receive synthetic pilot text. */
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { setTimeout as delay } from 'node:timers/promises'

export async function receiveTrial({ adb, controls, tap }, apk) {
  const fixture = 'org.operations.composer'
  const query = () => adb('exec-out', 'content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/draft')
  const markQuery = () => adb('exec-out', 'content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/draft-feedback')
  const expected = createHash('sha256').update(await readFile(apk)).digest('hex')
  const installed = (await adb('exec-out', 'pm', 'path', fixture)).match(/^package:(\/data\/app\/[\w~=./-]+\/base\.apk)$/)
  assert.ok(installed)
  const checkFixture = async () => assert.equal((await adb('exec-out', 'sha256sum', installed[1])).split(/\s+/)[0], expected)
  await checkFixture()
  const shown = await controls()
  assert.match(shown, /街角书店/)
  assert.doesNotMatch(shown, /不可发送/)
  assert.equal(await markQuery(), 'Row: 0 reference=closed')
  await tap('已核对全文，选择应用')
  for (const cancel of [true, false]) {
    await controls()
    await tap('离线试稿箱 · ' + fixture)
    assert.match(await controls(), /org\.operations\.composer\/\.Composer/)
    assert.match(await query(), /trial1\..*\.[0-9a-f]{64}$/)
    if (cancel) await tap('重新选择')
  }
  await checkFixture()
  await tap('确认将全文交给该应用')
  await delay(700)
  const windows = await adb('exec-out', 'dumpsys', 'window', 'displays')
  assert.match(windows.split('\n').find(s => s.includes('mCurrentFocus=')) || '',
    /org\.operations\.composer\/(?:org\.operations\.composer)?\.Composer\}/)
  await checkFixture()
  await adb('exec-out', 'uiautomator', 'dump', '/data/local/tmp/lesson.xml')
  const receipt = await adb('exec-out', 'cat', '/data/local/tmp/lesson.xml')
  assert.ok(receipt.includes('package="org.operations.composer"') && receipt.includes('text="离线样稿标题正文完全匹配"'))
  assert.equal(await query(), 'Row: 0 reference=closed')
  await adb('shell', 'input', 'keyevent', 'BACK')
  await delay(500)
  assert.doesNotMatch(await controls(), /街角书店|周日见面|确认将全文交给该应用/)
}
