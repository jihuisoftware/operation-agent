/** Confirm a local phone share in the installed app after its first web lesson. */
import assert from 'node:assert/strict'
import { expect } from '@playwright/test'
import { emulator } from './android-lab/emulator.mjs'
import { deviceChecks, servePhone } from './package-phone.mjs'
import { act, connect, installPrompts } from './package-transfer.mjs'

const active = 'org.operations.inbox'
const provider = 'content://org.operations.inbox.reference/article'

async function transport(phone) {
  const fixed = await deviceChecks(phone, active)
  const events = { reads: 0, denied: 0 }
  return servePhone(async args => {
    assert.ok(Array.isArray(args) && args.every(v => typeof v === 'string' && !/\s/.test(v)))
    if (args.join(' ') === 'devices -l') return Buffer.from(phone.serial + ' device usb:1 model:TestPhone transport_id:7\n')
    assert.deepEqual(args.slice(0, 3), ['-t', '7', 'exec-out'])
    const reading = !fixed.has(args.slice(3).join(' '))
    if (reading) {
      assert.deepEqual(args.slice(3), ['content', 'query', '--user', '0', '--uri', provider])
      await phone.focus()
    }
    const output = await phone.runner(args, AbortSignal.timeout(4200), 4 * 1024 * 1024)
    if (reading) {
      assert.match(output.toString().trim(), /^Row: 0 reference=a3\.[a-f0-9-]{36}\.[a-f0-9]{64}\.ja\/(forum|community)\/posts\.[a-f0-9]{64}$/)
      events.reads++
    }
    return output
  }, events)
}

async function share(phone, section) {
  const url = 'https://classroom.invalid/ja/' + section + '/posts/public'
  await phone.adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.ShareActivity', '-a', 'android.intent.action.SEND',
    '-t', 'text/plain', '--es', 'android.intent.extra.TEXT', url)
  assert.ok((await phone.controls()).includes(url))
  await phone.tap('允许电脑核对公开文章')
}

async function selectSite(window) {
  const panel = await connect(window)
  await panel.getByText('接收手机公开文章', { exact: true }).click()
  await panel.getByLabel('正文所属网站').selectOption({ label: '教学站' })
  return panel
}

export async function exercise(instance, window, home) {
  const [sdk, apk, consoleHome] = process.argv.slice(process.argv.indexOf('--phone-article') + 1)
  const phone = await emulator(sdk, apk, active, process.cwd(), false, false, consoleHome)
  const { server, events } = await transport(phone)
  const prompts = await installPrompts(instance, home, phone.sha, apk)
  try {
    await phone.adb('shell', 'wm', 'density', '160')
    await window.bringToFront()
    const rejected = await selectSite(window)
    await share(phone, 'forum')
    await act(rejected, '核对手机文章')
    await expect(rejected).toContainText('路径类型与所选正文规则不一致', {timeout: 20000})
    await expect(rejected.getByText('接收手机公开文章', {exact:true})).toHaveCount(0)
    assert.deepEqual(await prompts.jsonValue(), ['只读连接', '核对一次', '选择收件 APK'])
    assert.equal(events.reads, 1)
    await window.keyboard.press('Escape')
    await expect(rejected).toBeHidden()
    const panel = await selectSite(window)
    await share(phone, 'community')
    for (const reads of [3, 5]) {
      await act(panel, '核对手机文章')
      await expect.poll(() => events.reads, {timeout: 20000}).toBe(reads)
      await expect(panel).toContainText('已在资料库关联同一网址的公开文章', {timeout: 20000})
      await expect(panel).toContainText('手机 1 · 线索 1')
    }
    assert.deepEqual(await prompts.jsonValue(),
      ['只读连接', '核对一次', '选择收件 APK', '只读连接', '核对一次', '选择收件 APK', '确认登记', '核对一次', '确认登记'])
    assert.deepEqual(events, { reads: 5, denied: 0 })
    console.log('packaged article: one unrelated collection refused, correct receipt and replay both linked')
  } catch (error) {
    console.error('article prompts and provider calls', await prompts.jsonValue(), events)
    throw error
  } finally {
    server.close()
    await phone.adb('shell', 'am', 'force-stop', active)
    await phone.adb('shell', 'wm', 'density', 'reset')
  }
}
