/** Packaged app to a verified offline lesson emulator, with fixed provider operations only. */
import assert from 'node:assert/strict'
import { once } from 'node:events'
import { readFile, realpath } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { expect } from '@playwright/test'
import { emulator } from './android-lab/emulator.mjs'
import { act, installPrompts } from './package-transfer.mjs'
import { initialObservation } from './package-website.mjs'

const active = 'org.operations.lessonlab'
const uri = 'content://org.operations.lessonlab.samples/lesson'

async function transport(phone, stop) {
  const apk = (await phone.adb('exec-out', 'pm', 'path', active)).match(/^package:(\/data\/app\/[\w~=./-]+\/base\.apk)$/)
  assert.ok(apk)
  const fixed = new Set([
    'getprop ro.serialno', 'getprop ro.build.version.sdk', 'dumpsys power', 'dumpsys window policy',
    'dumpsys window displays', 'pm list packages -f -i --show-versioncode --user 0 ' + active, 'sha256sum ' + apk[1]
  ])
  const query = 'content query --user 0 --uri ' + uri
  const ledger = await realpath(await readFile('lesson-topic', 'utf8'))
  assert.ok(ledger.startsWith(await realpath('home/profile') + path.sep))
  const events = { stopped: false, trials: 0, saves: 0, denied: 0 }
  function granted(id = null) {
    const db = new DatabaseSync(ledger, { readOnly: true })
    try {
      return db.prepare("SELECT count(*) AS n FROM write_permits WHERE operation='lesson_card' AND (? IS NULL OR permit=?)")
        .get(id, id).n === 1
    } finally {
      db.close()
    }
  }
  async function forward(args) {
    assert.ok(Array.isArray(args) && args.every(arg => typeof arg === 'string' && !/\s/.test(arg)))
    if (args.join(' ') === 'devices -l') {
      return Buffer.from(phone.serial + ' device usb:1 model:TestPhone transport_id:7\n')
    }
    assert.deepEqual(args.slice(0, 3), ['-t', '7', 'exec-out'])
    const command = args.slice(3).join(' ')
    if (!fixed.has(command)) {
      await phone.focus()
      if (command === query) {
        // Interrupt only after a durable permit, regardless of the number of reads.
        if (stop && !events.stopped && granted()) {
          await phone.tap('停止并清空')
          events.stopped = true
        }
      } else {
        assert.equal(args.slice(3, 10).join(' '), 'content call --user 0 --uri ' + uri + ' --method')
        assert.equal(args.length, 13)
        assert.equal(args[11], '--arg')
        if (args[10] === 'rehearse') {
          assert.match(args[12], /^[a-f0-9-]{36}\.title$/)
          assert.equal(++events.trials, 1)
        } else {
          assert.equal(args[10], 'saveCard')
          assert.match(args[12], /^[a-f0-9-]{36}\.[a-f0-9]{32}$/)
          assert.equal(++events.saves, 1)
          assert.ok(!stop && granted(args[12].split('.')[1]))
        }
      }
    }
    return phone.runner(args, AbortSignal.timeout(4200), 4 * 1024 * 1024)
  }

  const server = createServer({ allowHalfOpen: true }, socket => {
    let body = ''
    socket.setEncoding('utf8')
    socket.on('error', () => { events.denied++ })
    socket.on('data', data => {
      if (body.length + data.length > 1024) { events.denied++; socket.destroy(); return }
      body += data
    })
    socket.on('end', async () => {
      try {
        socket.end(await forward(JSON.parse(body)))
      } catch {
        events.denied++
        socket.end()
      }
    })
  })
  server.listen(path.join(process.cwd(), 'phone.sock'))
  await once(server, 'listening')
  return { server, events }
}

async function teach(panel, phone, stop) {
  await panel.getByText('关联应用与示范学习', { exact: true }).click()
  await panel.getByLabel('手机应用对应的网站').selectOption({ label: '教学场' })
  await act(panel, '查看关联记录')
  await expect(panel.getByText('关联前台应用', { exact: true })).toBeVisible()
  for (const [topic, action, next] of [
    ['山野', '关联前台应用', '采集第二次示范'],
    ['海岸', '采集第二次示范', '试跑第三组素材']
  ]) {
    await phone.tap(topic, '搜索', '填标题', '向电脑展示这次示范')
    await act(panel, action)
    await expect(panel.getByText(next, { exact: true })).toBeVisible({ timeout: 20000 })
  }
  await phone.tap('书店', '搜索并填标题')
  await act(panel, '试跑第三组素材')
  await expect(panel.getByText('存到手机练习板', { exact: true })).toBeVisible({ timeout: 25000 })
  assert.match(await phone.controls(), /本地草稿\s+书店一日/)
  await phone.tap('允许存卡一次或展示原回执')
  await act(panel, '存到手机练习板')
  const result = stop ? '仅核对存卡回执' : '已存到手机练习板，无需再存。'
  await expect(panel.getByText(result, { exact: true })).toBeVisible({ timeout: 25000 })
  await act(panel, '查看关联记录')
  await expect(panel.getByText(result, { exact: true })).toBeVisible()
  await expect(panel.getByText('取消本次领取', { exact: true })).toHaveCount(0)
  assert.match(await phone.controls(), stop ? /手机已存 0 张/ : /手机已存 1 张/)
}

export async function exerciseLesson(instance, window, home) {
  const [sdk, apk, consoleHome] = process.argv.slice(process.argv.indexOf('--phone-lesson') + 1)
  const stop = process.argv.includes('--stop-at-grant')
  const phone = await emulator(sdk, apk, active, process.cwd(), false, !stop, consoleHome)
  const { server, events } = await transport(phone, stop)
  try {
    await phone.adb('shell', 'wm', 'density', '160')
    await phone.adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.LessonActivity')
    assert.match(await phone.controls(), /手机已存 0 张/)
    const prompts = await installPrompts(instance, home, phone.sha, apk)
    await window.bringToFront()
    await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({ timeout: 15000 })
    await initialObservation()
    await act(window, '连接手机')
    const panel = window.getByRole('dialog')
    try {
      await act(panel, '检查 USB 设备')
      await expect(panel).toContainText('TestPhone')
      await act(panel, '只读连接')
      await expect(panel).toContainText('已只读连接')
      await teach(panel, phone, stop)
      assert.deepEqual(await prompts.jsonValue(),
        ['只读连接', '关联当前应用', '选择教学 APK', '采集第二次示范', '试跑一次', '存入手机练习板'])
      assert.deepEqual(events, { stopped: stop, trials: 1, saves: stop ? 0 : 1, denied: 0 })
      console.log('packaged lesson: two samples, one trial, durable permit verified, saves:', events.saves, 'stopped:', stop)
    } catch (error) {
      console.error('lesson', events, await prompts.jsonValue(), (await panel.getByRole('alert').allTextContents()).join(' ').slice(0, 164))
      throw error
    }
  } finally {
    server.close()
    await phone.adb('shell', 'wm', 'density', 'reset')
  }
}
